import asyncio
import base64
import binascii
import math
import os
import re
import socket
import sys
import unicodedata
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import (
    FastAPI, Depends, HTTPException, Request, Response,
    WebSocket, WebSocketDisconnect,
)
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, delete, func, or_, select, text
from sqlalchemy.orm import Session, aliased

from database import (Base, engine, SessionLocal, columnas_faltantes, actualizar_esquema, preparar_stock, RUTA_BD,
                      base_nueva, marcar_al_dia, migraciones_pendientes, migrar)
from models import (Producto, Movimiento, Usuario, Sesion, IntentoFallido, Proveedor, RecetaInsumo, Empresa,
                    Presentacion, Lote, Registro, Almacen, StockActual, ReprocesoInsumo)
from seguridad import hashear_clave, verificar_clave, nuevo_token
import respaldo
import correo
import numeros
import tipos
import excel
import licencia
import actualizacion
import nombre_red

BASE_DIR = Path(__file__).parent
COOKIE = "sesion"
DURACION_SESION = timedelta(hours=12)      # como máximo, aunque se use
# Sin usar la app este tiempo, la sesión se cierra (INVENTARIO_INACTIVIDAD_MIN cambia los 15 minutos)
INACTIVIDAD = timedelta(minutes=float(os.environ.get("INVENTARIO_INACTIVIDAD_MIN") or 15))
ANOTAR_ACTIVIDAD = timedelta(seconds=30)    # no se escribe en la base en cada pedido
MAX_INTENTOS = 5            # fallos seguidos desde un mismo equipo
MAX_INTENTOS_USUARIO = 30   # fallos para un usuario desde todos los equipos juntos
BLOQUEO = timedelta(minutes=10)

_nueva = base_nueva()
Base.metadata.create_all(engine)
if _nueva:
    marcar_al_dia()   # nace con el esquema actual: no hay nada que migrar
elif columnas_faltantes() or migraciones_pendientes():
    # Antes de modificar la base se guarda una copia, por si algo sale mal
    print("Actualizando la base de datos. Copia previa:", respaldo.hacer_respaldo("antes-de-actualizar"))
    actualizar_esquema()
    for numero in migrar():
        print(f"Migración {numero} aplicada")
preparar_stock()


INICIO = datetime.now()   # desde cuándo está funcionando (va en el reporte de estado)


async def respaldos_periodicos():
    """Revisa cada hora si toca hacer la copia diaria de la base de datos y el reporte de estado."""
    while True:
        try:
            ruta = await asyncio.to_thread(respaldo.respaldar_si_toca)
            if ruta:
                print(f"Respaldo guardado en {ruta}")
        except Exception as e:
            print(f"No se pudo hacer el respaldo: {e}")
        try:
            ruta = await asyncio.to_thread(respaldo.externa_si_toca)
            if ruta:
                print(f"Copia externa guardada en {ruta}")
        except Exception as e:
            print(f"No se pudo hacer la copia externa: {e}")
        try:
            await asyncio.to_thread(avisar_problemas_copias)
        except Exception as e:
            print(f"No se pudo avisar de los problemas de las copias: {e}")
        try:
            await asyncio.to_thread(enviar_reporte_si_toca)
        except Exception as e:
            print(f"No se pudo enviar el reporte de estado: {e}")
        await asyncio.sleep(3600)


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    # La empresa toma el nombre y RUC de la licencia (una licencia rara nunca impide arrancar)
    try:
        with SessionLocal() as db:
            aplicar_licencia(db)
    except Exception as e:
        print(f"No se pudo aplicar la licencia: {e}")
    asignar_almacen_principal()
    nombre_red.iniciar()   # http://inventario.local en la red (solo la app instalada)
    tarea = asyncio.create_task(respaldos_periodicos())
    yield
    tarea.cancel()


app = FastAPI(lifespan=ciclo_de_vida)
NOMBRES_CAMPOS = {
    "cantidad": "la cantidad", "motivo": "el motivo", "stock_minimo": "el stock mínimo",
    "codigo": "el código", "nombre": "el nombre", "unidad": "la unidad", "tipo": "el tipo",
    "username": "el usuario", "clave": "la contraseña", "nueva": "la contraseña nueva",
    "actual": "la contraseña actual", "contado": "la cantidad contada", "nota": "la nota",
    "desde": "la fecha inicial", "hasta": "la fecha final", "rol": "el rol",
}


@app.exception_handler(RequestValidationError)
async def datos_no_validos(_request: Request, error: RequestValidationError):
    """Responde con un mensaje entendible en vez del detalle técnico de la validación."""
    primero = error.errors()[0] if error.errors() else {}
    campo = next((str(c) for c in reversed(primero.get("loc", ())) if isinstance(c, str)), "")
    nombre = NOMBRES_CAMPOS.get(campo, "un dato")
    tipo = primero.get("type", "")
    if tipo == "string_too_long":
        mensaje = f"Revisa {nombre}: es demasiado largo (máximo {primero.get('ctx', {}).get('max_length')} caracteres)."
    elif tipo in ("less_than_equal", "greater_than_equal", "finite_number"):
        mensaje = f"Revisa {nombre}: el número no es válido o es demasiado grande."
    elif tipo == "missing":
        mensaje = f"Falta {nombre}."
    else:
        mensaje = f"Revisa {nombre}: el valor no es válido."
    return JSONResponse(status_code=422, content={"detail": mensaje})


@app.middleware("http")
async def revisar_version(request: Request, call_next):
    """Páginas, estilos y scripts: el navegador puede guardarlos, pero debe preguntar si cambiaron
    antes de usarlos. Así, tras actualizar la app, nadie se queda con un archivo viejo."""
    respuesta = await call_next(request)
    tipo = respuesta.headers.get("content-type", "")
    if "Cache-Control" not in respuesta.headers and (
            request.url.path.startswith("/recursos/") or tipo.startswith("text/html")):
        respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta


LIBRES_SIN_LICENCIA = ("/activar", "/licencia", "/recursos/", "/marca", "/manifest.json", "/sw.js",
                        "/favicon.ico", "/manual", "/version")


@app.middleware("http")
async def exigir_licencia(request: Request, call_next):
    """En la versión instalada, sin una licencia válida solo se puede ver la pantalla de activación."""
    ruta = request.url.path
    if licencia.requerida() and not ruta.startswith(LIBRES_SIN_LICENCIA):
        est = licencia.estado()
        if not est["valida"]:
            if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                return RedirectResponse("/activar")
            return JSONResponse(status_code=403, content={"detail": est["mensaje"] or "Falta activar la licencia"})
    return await call_next(request)


METODOS_QUE_CAMBIAN = ("POST", "PUT", "PATCH", "DELETE")


@app.middleware("http")
async def mismo_origen(request: Request, call_next):
    """Lo que cambia datos solo se acepta desde las páginas del propio inventario.

    La cookie de sesión también viaja si otra página del mismo equipo (otro puerto en la misma IP o en
    inventario.local) envía un formulario hacia acá. El navegador dice de dónde viene el pedido (Origin o
    Sec-Fetch-Site); si es de otro lado, se rechaza. Los programas que no son navegador no envían ninguna
    de las dos cabeceras y no llevan la cookie de nadie, así que no cambia nada para ellos."""
    if request.method in METODOS_QUE_CAMBIAN:
        origen = request.headers.get("origin")
        if origen is not None:
            permitidos = {h.lower() for h in (request.headers.get("host"), request.headers.get("x-forwarded-host")) if h}
            if origen == "null" or urlsplit(origen).netloc.lower() not in permitidos:
                return JSONResponse(status_code=403, content={"detail": "Pedido rechazado: no viene de una página del inventario"})
        elif request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return JSONResponse(status_code=403, content={"detail": "Pedido rechazado: no viene de una página del inventario"})
    return await call_next(request)


app.mount("/recursos", StaticFiles(directory=BASE_DIR / "static" / "recursos"), name="recursos")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- Autenticación ----------
def reservar_intento(db: Session, username: str, origen: str) -> IntentoFallido:
    """Anota el intento ANTES de revisar la contraseña y revisa los límites contándolo.

    Así varios intentos a la vez no se saltan el límite: SQLite guarda las escrituras de a una,
    y cada intento ya ve a los anteriores. El bloqueo es por usuario y equipo de origen: los fallos
    desde otro equipo no impiden entrar al dueño de la cuenta. Además hay un tope por usuario
    (MAX_INTENTOS_USUARIO) para muchos equipos a la vez. Si la contraseña resulta correcta, se borra."""
    intento = IntentoFallido(username=username[:50], origen=origen[:64])
    db.add(intento)
    # Se aprovecha para borrar intentos viejos, que ya no bloquean
    db.execute(delete(IntentoFallido).where(IntentoFallido.fecha < datetime.now() - timedelta(days=1)))
    db.commit()
    desde = datetime.now() - BLOQUEO
    recientes = select(func.count(IntentoFallido.id)).where(
        IntentoFallido.username == intento.username, IntentoFallido.fecha > desde)
    del_equipo = db.scalar(recientes.where(IntentoFallido.origen == intento.origen))
    del_usuario = db.scalar(recientes)
    if del_equipo > MAX_INTENTOS or del_usuario > MAX_INTENTOS_USUARIO:
        # Bloqueado: este intento no cuenta, así un solo equipo no puede llegar al tope del usuario
        db.delete(intento)
        db.commit()
        raise HTTPException(429, "Demasiados intentos fallidos. Espera 10 minutos.")
    return intento


def desbloquear(db: Session, username: str):
    db.execute(delete(IntentoFallido).where(IntentoFallido.username == username))


def bloquear_escritura(db: Session):
    """Toma el bloqueo de escritura de SQLite antes de leer el stock.

    Así dos operaciones que cambian stock al mismo tiempo (aunque vengan de dos servidores
    distintos) se atienden una detrás de otra, y no pueden dejar el stock en negativo.
    Debe llamarse antes de leer los datos que se van a revisar."""
    db.execute(text("UPDATE productos SET id = id WHERE 0"))


def usuario_desde_token(db: Session, token: str | None) -> Usuario | None:
    if not token:
        return None
    sesion = db.get(Sesion, token)
    if not sesion:
        return None
    ahora = datetime.now()
    ultima = sesion.ultima_actividad or sesion.creada
    if ahora - sesion.creada > DURACION_SESION or ahora - ultima > INACTIVIDAD:
        db.delete(sesion)
        db.commit()
        return None
    if ahora - ultima > ANOTAR_ACTIVIDAD:
        sesion.ultima_actividad = ahora
        db.commit()
    usuario = db.get(Usuario, sesion.usuario_id)
    if not usuario or not usuario.activo:
        return None
    return usuario


def usuario_actual(request: Request, db: Session = Depends(get_db)) -> Usuario:
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        raise HTTPException(401, "Debes iniciar sesión")
    return usuario


def solo_admin(usuario: Usuario = Depends(usuario_actual)) -> Usuario:
    if usuario.rol != "admin":
        raise HTTPException(403, "Solo el administrador puede hacer esto")
    return usuario


# ---------- Tiempo real ----------
def sesion_vigente(db: Session, token: str | None) -> bool:
    """Como usuario_desde_token pero sin anotar actividad: un aviso recibido no es usar la app."""
    sesion = db.get(Sesion, token) if token else None
    if not sesion:
        return False
    ahora = datetime.now()
    if ahora - sesion.creada > DURACION_SESION or ahora - (sesion.ultima_actividad or sesion.creada) > INACTIVIDAD:
        return False
    usuario = db.get(Usuario, sesion.usuario_id)
    return bool(usuario and usuario.activo)


class GestorConexiones:
    """Guarda a todos los que están conectados (con su sesión) y les avisa de los cambios.

    Antes de cada aviso se revisa que la sesión siga vigente: quien cerró sesión, fue desactivado
    o dejó vencer la sesión deja de recibir avisos y su conexión se cierra."""

    def __init__(self):
        self.conexiones: dict[WebSocket, str] = {}

    async def conectar(self, ws: WebSocket, token: str):
        await ws.accept()
        self.conexiones[ws] = token

    def desconectar(self, ws: WebSocket):
        self.conexiones.pop(ws, None)

    async def avisar(self, mensaje: dict):
        if not self.conexiones:
            return
        with SessionLocal() as db:
            vigentes = {ws: sesion_vigente(db, token) for ws, token in list(self.conexiones.items())}
        for ws, vigente in vigentes.items():
            if not vigente:
                self.desconectar(ws)
                try:
                    await ws.close(code=1008)
                except Exception:
                    pass
                continue
            try:
                await ws.send_json(mensaje)
            except Exception:
                self.desconectar(ws)


def mismo_origen(origen: str | None, host: str | None) -> bool:
    """Sin cabecera Origin (apps que no son navegador) se acepta; con ella, debe ser este mismo servidor."""
    if not origen:
        return True
    return bool(host) and origen.split("://", 1)[-1].rstrip("/").lower() == host.lower()


gestor = GestorConexiones()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    token = ws.cookies.get(COOKIE)
    db = SessionLocal()
    try:
        usuario = usuario_desde_token(db, token)
    finally:
        db.close()
    if not usuario or not mismo_origen(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=1008)
        return
    await gestor.conectar(ws, token)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        gestor.desconectar(ws)


# ---------- Modelos de datos que recibe la API ----------
# Límites razonables para cantidades: evitan números absurdos, infinitos o "NaN"
MAX_CANTIDAD = 1_000_000
MAX_PRECIO = 10_000_000


class Credenciales(BaseModel):
    username: str = Field(max_length=50)
    clave: str = Field(max_length=200)


class UsuarioNuevo(BaseModel):
    username: str = Field(max_length=50)
    nombre: str = Field(max_length=100)
    clave: str = Field(max_length=200)
    rol: str = "operario"


class UsuarioEditado(BaseModel):
    username: str = Field(max_length=50)
    nombre: str = Field(max_length=100)
    rol: str


ROLES = ("admin", "operario")


def limpiar_usuario(username: str, nombre: str, rol: str) -> tuple[str, str]:
    """Normaliza usuario y nombre y revisa que los datos sean válidos."""
    username, nombre = username.strip().lower(), nombre.strip()
    if not username or not nombre:
        raise HTTPException(400, "Usuario y nombre son obligatorios")
    if " " in username:
        raise HTTPException(400, "El usuario para entrar no puede tener espacios")
    if rol not in ROLES:
        raise HTTPException(400, "Rol no válido")
    return username, nombre


class ClaveNueva(BaseModel):
    clave: str = Field(max_length=200)


class CambioClave(BaseModel):
    actual: str = Field(max_length=200)
    nueva: str = Field(max_length=200)


def validar_clave(clave: str):
    if len(clave) < 8:
        raise HTTPException(400, "La contraseña debe tener al menos 8 caracteres")


def cerrar_otras_sesiones(db: Session, usuario_id: int, conservar: str | None = None):
    """Obliga a volver a entrar en los demás dispositivos tras cambiar la contraseña."""
    for sesion in db.scalars(select(Sesion).where(Sesion.usuario_id == usuario_id)).all():
        if sesion.token != conservar:
            db.delete(sesion)


class ProductoNuevo(BaseModel):
    codigo: str = Field(max_length=50)
    nombre: str = Field(max_length=200)
    tipo: str = "insumo"
    unidad: str = Field("unidad", max_length=20)
    stock_minimo: float = Field(0, allow_inf_nan=False, le=MAX_CANTIDAD)
    # None = no se envió: al crear vale 0, al editar se conserva el valor anterior
    costo: float | None = Field(None, allow_inf_nan=False, le=MAX_PRECIO)
    precio: float | None = Field(None, allow_inf_nan=False, le=MAX_PRECIO)
    proveedor_id: int | None = None  # proveedor habitual; si no se envía, se conserva
    # None = no se envió: al crear vale False / 0, al editar se conserva
    usa_lotes: bool | None = None
    vida_util_dias: int | None = Field(None, ge=0, le=36500)
    fiscalizado: bool | None = None


class ProveedorNuevo(BaseModel):
    nombre: str = Field(max_length=120)
    ruc: str = Field("", max_length=20)
    telefono: str = Field("", max_length=40)
    contacto: str = Field("", max_length=100)
    notas: str = Field("", max_length=300)


def proveedor_valido(db: Session, proveedor_id: int | None) -> int | None:
    """Revisa que el proveedor exista y esté activo (None = sin proveedor)."""
    if proveedor_id is None:
        return None
    proveedor = db.get(Proveedor, proveedor_id)
    if not proveedor:
        raise HTTPException(400, "Ese proveedor no existe")
    if not proveedor.activo:
        raise HTTPException(400, f"{proveedor.nombre} está desactivado")
    return proveedor.id


TIPOS_PRODUCTO = ("insumo", "terminado")


def limpiar_producto(datos: ProductoNuevo) -> dict:
    """Quita espacios y revisa los datos de un producto antes de guardarlo."""
    limpio = {
        "codigo": datos.codigo.strip().upper(),
        "nombre": datos.nombre.strip(),
        "tipo": datos.tipo,
        "unidad": datos.unidad.strip() or "unidad",
        "stock_minimo": datos.stock_minimo,
    }
    if not limpio["codigo"] or not limpio["nombre"]:
        raise HTTPException(400, "El código y el nombre son obligatorios")
    if limpio["tipo"] not in TIPOS_PRODUCTO:
        raise HTTPException(400, "El tipo debe ser insumo o producto terminado")
    if limpio["stock_minimo"] < 0:
        raise HTTPException(400, "El stock mínimo no puede ser negativo")
    for campo, nombre in (("costo", "El costo"), ("precio", "El precio")):
        valor = getattr(datos, campo)
        if valor is not None:
            if valor < 0:
                raise HTTPException(400, f"{nombre} no puede ser negativo")
            limpio[campo] = numeros.costo(valor)
    if datos.usa_lotes is not None:
        limpio["usa_lotes"] = datos.usa_lotes
    if datos.vida_util_dias is not None:
        limpio["vida_util_dias"] = datos.vida_util_dias
    if datos.fiscalizado is not None:
        limpio["fiscalizado"] = datos.fiscalizado
    if limpio["tipo"] == "terminado":
        limpio["fiscalizado"] = False   # solo los insumos son fiscalizados
    return limpio


class MovimientoNuevo(BaseModel):
    cantidad: float = Field(allow_inf_nan=False, ge=-MAX_CANTIDAD, le=MAX_CANTIDAD)
    motivo: str = Field(max_length=100)
    # Solo para entradas registradas por un administrador: cuánto costó cada unidad
    costo_unitario: float | None = Field(None, allow_inf_nan=False, ge=0, le=MAX_PRECIO)
    # Solo en compras. Si no se envía, se usa el proveedor habitual del producto
    proveedor_id: int | None = None
    # Solo en "producción terminada": descontar los insumos de la receta
    usar_receta: bool = True
    # Si se registra en una presentación (cilindros, cajas…): cantidad y costo_unitario van por presentación
    presentacion_id: int | None = None
    # En qué almacén (None = el principal). En producción, de qué almacén salen los insumos (None = el mismo)
    almacen_id: int | None = None
    almacen_insumos_id: int | None = None
    # Productos con lotes. Entradas: código del lote (nuevo o existente) y vencimiento.
    # Salidas: de qué lote sale (0 = el stock que quedó sin lote)
    lote: str | None = Field(None, max_length=50)
    vencimiento: date | None = None
    lote_id: int | None = None
    # Devolución: de lo devuelto, cuánto viene con fallas (va al almacén Reproceso). Misma unidad que cantidad
    defectuosas: float | None = Field(None, allow_inf_nan=False, ge=0, le=MAX_CANTIDAD)
    # Producción con reproceso: unidades con fallas que se agregan (salen del almacén Reproceso), de qué
    # lote (0 = sin lote, None = primero lo que vence antes) y para cuántas unidades es la materia prima
    # nueva (None = lo producido menos lo reprocesado). Misma unidad que cantidad
    reproceso: float | None = Field(None, allow_inf_nan=False, ge=0, le=MAX_CANTIDAD)
    reproceso_lote_id: int | None = None
    base_receta: float | None = Field(None, allow_inf_nan=False, ge=0, le=MAX_CANTIDAD)
    # N° de guía o factura, cliente (ventas y devoluciones) y precio de esta venta (solo administrador)
    documento: str | None = Field(None, max_length=60)
    cliente: str | None = Field(None, max_length=120)
    precio_unitario: float | None = Field(None, allow_inf_nan=False, ge=0, le=MAX_PRECIO)
    # Si pasó otro día (se olvidaron de anotarlo): hasta DIAS_ATRAS días antes, nunca en el futuro
    fecha: date | None = None


MOTIVO_PRODUCCION = "producción terminada"
MOTIVO_DEVOLUCION = "devolución"
DIAS_ATRAS = 90   # hasta cuántos días antes se puede registrar algo que no se anotó ese día


def fecha_del_movimiento(dia: date | None) -> datetime:
    """Ahora, o el día indicado (si se olvidaron de anotarlo) a la misma hora. Nunca en el futuro."""
    ahora = datetime.now()
    if dia is None or dia == ahora.date():
        return ahora
    if dia > ahora.date():
        raise HTTPException(400, "La fecha no puede ser posterior a hoy")
    if dia < ahora.date() - timedelta(days=DIAS_ATRAS):
        raise HTTPException(400, f"Solo se puede registrar hasta {DIAS_ATRAS} días atrás")
    return datetime.combine(dia, ahora.time())


MOTIVO_STOCK_INICIAL = "inventario inicial"   # lo que ya había al empezar (también al importar de Excel): no es una compra


class LineaReceta(BaseModel):
    insumo_id: int
    cantidad: float = Field(allow_inf_nan=False, le=MAX_CANTIDAD)


class RecetaNueva(BaseModel):
    rinde: float = Field(allow_inf_nan=False, le=MAX_CANTIDAD)
    insumos: list[LineaReceta] = Field(max_length=50)


class Anulacion(BaseModel):
    motivo: str = Field(max_length=200)


class EstadoActivo(BaseModel):
    activo: bool


class LineaConteo(BaseModel):
    producto_id: int
    contado: float = Field(allow_inf_nan=False, le=MAX_CANTIDAD)
    esperado: float = Field(allow_inf_nan=False)  # stock que mostraba el sistema cuando se contó


class Conteo(BaseModel):
    lineas: list[LineaConteo] = Field(max_length=2000)
    nota: str = Field("", max_length=60)
    almacen_id: int | None = None   # qué almacén se contó (None = el principal)


# Solo los movimientos no anulados cuentan para el stock y los reportes
VIGENTE = Movimiento.anulado.is_(False)
VENTANA_ANULAR = timedelta(minutes=30)


def puede_anular(m: Movimiento, usuario: Usuario) -> bool:
    """El admin anula cualquiera; un operario solo los suyos de los últimos 30 minutos."""
    if m.anulado or m.origen_id is not None:   # un consumo se anula junto con su producción
        return False
    if usuario.rol == "admin":
        return True
    return m.usuario_id == usuario.id and datetime.now() - m.fecha <= VENTANA_ANULAR


# ---------- Registro de cambios ----------
def registrar(db: Session, usuario: Usuario | None, tipo: str, descripcion: str) -> None:
    """Anota un cambio. Se guarda junto con el cambio (mismo commit): si el cambio falla, no queda anotado."""
    db.add(Registro(usuario_id=usuario.id if usuario else None, usuario=usuario.nombre if usuario else "Sistema",
                    tipo=tipo, descripcion=descripcion[:1000]))


def mostrar_valor(v) -> str:
    if v is None or v == "":
        return "vacío"
    if isinstance(v, bool):
        return "sí" if v else "no"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def diferencias(antes: dict, despues: dict, nombres: dict[str, str]) -> list[str]:
    """['nombre: Lejía → Lejía 1 L', 'stock mínimo: 10 → 40'] con los campos que cambiaron."""
    return [f"{nombre}: {mostrar_valor(antes.get(clave))} → {mostrar_valor(despues[clave])}"
            for clave, nombre in nombres.items() if clave in despues and antes.get(clave) != despues[clave]]


CAMPOS_PRODUCTO = {"codigo": "código", "nombre": "nombre", "tipo": "tipo", "unidad": "unidad",
                   "stock_minimo": "stock mínimo", "costo": "costo", "precio": "precio", "proveedor": "proveedor",
                   "usa_lotes": "controla lotes", "vida_util_dias": "vida útil (días)",
                   "fiscalizado": "fiscalizado"}


def datos_para_registro(db: Session, producto: Producto) -> dict:
    proveedor = db.get(Proveedor, producto.proveedor_id) if producto.proveedor_id else None
    return {**{c: getattr(producto, c) for c in CAMPOS_PRODUCTO if c != "proveedor"},
            "proveedor": proveedor.nombre if proveedor else None}


# ---------- Almacenes ----------
NO_TRASLADO = Movimiento.tipo != "traslado"   # un traslado no es entrada ni salida del negocio


def almacen_principal(db: Session) -> Almacen:
    """El primer almacén activo (sin contar el de reproceso). Si no hay ninguno, se crea el «Almacén principal»."""
    a = db.scalar(select(Almacen).where(Almacen.activo, Almacen.reproceso.is_(False)).order_by(Almacen.id))
    if a:
        return a
    a = db.scalar(select(Almacen).where(Almacen.reproceso.is_(False)).order_by(Almacen.id))
    if a:
        a.activo = True
    else:
        a = Almacen(nombre="Almacén principal")
        db.add(a)
    db.flush()
    return a


def asignar_almacen_principal() -> None:
    """Los movimientos de antes de que existieran los almacenes quedan en el principal."""
    try:
        with SessionLocal() as db:
            principal = almacen_principal(db)
            db.execute(text("UPDATE movimientos SET almacen_id = :a WHERE almacen_id IS NULL"), {"a": principal.id})
            db.commit()
    except Exception as e:
        print(f"No se pudo asignar el almacén principal: {e}")


def resolver_almacen(db: Session, almacen_id: int | None) -> Almacen:
    if almacen_id is None:
        return almacen_principal(db)
    a = db.get(Almacen, almacen_id)
    if not a:
        raise HTTPException(400, "Ese almacén no existe. Recarga la página.")
    if not a.activo:
        raise HTTPException(400, f"El almacén {a.nombre} está desactivado")
    return a


def almacenes_activos(db: Session) -> list[Almacen]:
    almacen_principal(db)
    return list(db.scalars(select(Almacen).where(Almacen.activo).order_by(Almacen.id)))


def calcular_stock(db: Session, producto_id: int, almacen_id: int | None = None) -> float:
    """Stock del producto: en total, o en un almacén (de la tabla stock_actual, sin sumar movimientos)."""
    db.flush()   # lo pendiente de esta sesión pasa a la base y los triggers lo suman
    consulta = select(func.coalesce(func.sum(StockActual.stock), 0)).where(StockActual.producto_id == producto_id)
    if almacen_id is not None:
        consulta = consulta.where(StockActual.almacen_id == almacen_id)
    return round(db.scalar(consulta), 9)


def stock_por_almacen(db: Session) -> dict[int, dict[int, float]]:
    """{producto_id: {almacen_id: stock}} de todos los productos, en una sola consulta."""
    resultado: dict[int, dict[int, float]] = {}
    for pid, aid, s in db.execute(select(StockActual.producto_id, StockActual.almacen_id, StockActual.stock)
                                  .where(StockActual.almacen_id != 0)):
        resultado.setdefault(pid, {})[aid] = round(s or 0, 6)
    return resultado


def consulta_stock():
    """Productos con su stock, último movimiento y estado (agotado / bajo / ok)."""
    totales = (
        select(
            StockActual.producto_id,
            func.round(func.sum(StockActual.stock), 9).label("stock"),
            func.max(StockActual.ultimo).label("ultimo"),
        )
        .group_by(StockActual.producto_id)
        .subquery()
    )
    stock = func.coalesce(totales.c.stock, 0)
    estado = case(
        # Recién creado, sin ningún movimiento todavía: no es una alarma de «agotado»
        (and_(totales.c.ultimo.is_(None), stock <= 0), "nuevo"),
        (stock <= 0, "agotado"),
        (stock <= Producto.stock_minimo, "bajo"),
        else_="ok",
    )
    return (
        select(Producto, stock.label("stock"), totales.c.ultimo, estado.label("estado"))
        .outerjoin(totales, totales.c.producto_id == Producto.id)
    ), stock, estado


def es_admin(usuario: Usuario) -> bool:
    return usuario.rol == "admin"


def montos(producto: Producto, stock: float) -> dict:
    """Costo, precio y valor del stock de un producto (solo se muestran al administrador)."""
    return {"costo": producto.costo, "precio": producto.precio,
            "valor": numeros.dinero(max(stock, 0) * producto.costo)}


ALARMAS = ("bajo", "agotado")   # «nuevo» (recién creado, sin movimientos) no es una alarma


def estado_stock(stock: float, minimo: float) -> str:
    if stock <= 0:
        return "agotado"
    if stock <= minimo:
        return "bajo"
    return "ok"


# ---------- Páginas ----------
def pagina(nombre: str) -> FileResponse:
    return FileResponse(BASE_DIR / "static" / nombre)


# ---------- Marca de la empresa ----------
# Sin empresa configurada, la app muestra la marca de quien la hizo (GVA · Technological Solution).
RECURSOS = BASE_DIR / "static" / "recursos"
ICONOS_DEFECTO = {64: "favicon-64.png", 180: "icono-180.png", 192: "icono-192.png", 512: "icono-512.jpg"}
FONDOS_LOGO = ("oscuro", "claro", "transparente")
MAX_IMAGEN = 2_000_000


def aplicar_licencia(db: Session) -> dict | None:
    """Si hay licencia válida, el nombre y el RUC de la empresa son los de la licencia."""
    est = licencia.estado()
    if not est["valida"]:
        return None
    e = db.get(Empresa, 1) or Empresa(id=1, nombre_corto=est["empresa"][:15])
    if e.nombre != est["empresa"] or (e.ruc or "") != est["ruc"]:
        e.nombre, e.ruc = est["empresa"], est["ruc"]
        e.actualizado = datetime.now()
        db.add(e)
        db.commit()
    return est


def empresa_configurada(db: Session) -> Empresa | None:
    e = db.get(Empresa, 1)
    return e if e and e.nombre else None


def marca_para_correo() -> dict:
    """Marca que llevan los correos: la de la empresa si está configurada."""
    with SessionLocal() as db:
        e = empresa_configurada(db)
        if not e:
            return correo.marca_por_defecto()
        if not e.logo:
            return {"nombre": e.nombre, "logo": None, "logo_tipo": "", "logo_fondo": "claro", "propia": True}
        return {"nombre": e.nombre, "logo": e.logo, "logo_tipo": e.logo_tipo, "logo_fondo": e.logo_fondo, "propia": True}


correo.obtener_marca = marca_para_correo


def datos_marca(db: Session) -> dict:
    e = empresa_configurada(db)
    if not e:
        return {"configurada": False, "nombre": "Technological Solution", "nombre_corto": "Inventario GVA",
                "logo_fondo": "oscuro", "logo_propio": False, "version": 0}
    return {"configurada": True, "nombre": e.nombre, "nombre_corto": e.nombre_corto or e.nombre[:15],
            "logo_fondo": e.logo_fondo if e.logo else "oscuro", "logo_propio": bool(e.logo),
            "ruc": e.ruc or "", "direccion": e.direccion or "", "telefono": e.telefono or "",
            "version": int(e.actualizado.timestamp())}


def decodificar_imagen(texto: str) -> tuple[bytes, str]:
    """Imagen enviada como texto base64 (o data URL). Se revisa el formato real, no el nombre."""
    if "," in texto[:100]:
        texto = texto.split(",", 1)[1]
    try:
        datos = base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "La imagen no es válida")
    if len(datos) > MAX_IMAGEN:
        raise HTTPException(400, "La imagen pesa más de 2 MB. Usa una más liviana.")
    if datos[:8] == b"\x89PNG\r\n\x1a\n":
        return datos, "image/png"
    if datos[:3] == b"\xff\xd8\xff":
        return datos, "image/jpeg"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return datos, "image/webp"
    raise HTTPException(400, "Formato de imagen no admitido: usa PNG, JPG o WEBP")


SIN_CACHE = {"Cache-Control": "no-cache"}


@app.get("/marca")
def ver_marca(db: Session = Depends(get_db)):
    """Público: lo usa el inicio de sesión antes de entrar."""
    return datos_marca(db)


@app.get("/marca/logo")
def logo_marca(db: Session = Depends(get_db)):
    e = empresa_configurada(db)
    if e and e.logo:
        return Response(e.logo, media_type=e.logo_tipo, headers=SIN_CACHE)
    return FileResponse(RECURSOS / "logo-gva.jpg", media_type="image/jpeg", headers=SIN_CACHE)


@app.get("/marca/icono/{tam}")
def icono_marca(tam: int, db: Session = Depends(get_db)):
    if tam not in ICONOS_DEFECTO:
        raise HTTPException(404, "No existe ese tamaño de ícono")
    e = empresa_configurada(db)
    propio = getattr(e, f"icono_{tam}") if e else None
    if propio:
        return Response(propio, media_type="image/png", headers=SIN_CACHE)
    archivo = ICONOS_DEFECTO[tam]
    return FileResponse(RECURSOS / archivo, media_type="image/jpeg" if archivo.endswith(".jpg") else "image/png",
                        headers=SIN_CACHE)


@app.get("/manifest.json")
def manifiesto(db: Session = Depends(get_db)):
    """Lo que muestra el celular al agregar la app a la pantalla de inicio."""
    m = datos_marca(db)
    tipo_512 = "image/png" if m["logo_propio"] else "image/jpeg"
    return JSONResponse({
        "name": f"Inventario · {m['nombre']}", "short_name": m["nombre_corto"],
        "description": "Control de inventario: entradas, salidas, stock bajo, producción y compras.",
        "lang": "es", "start_url": "/", "scope": "/", "display": "standalone", "orientation": "portrait",
        "background_color": "#0B0D24", "theme_color": "#0B0D24",
        "icons": [
            {"src": f"/marca/icono/192?v={m['version']}", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": f"/marca/icono/512?v={m['version']}", "sizes": "512x512", "type": tipo_512, "purpose": "any"},
            {"src": f"/marca/icono/512?v={m['version']}", "sizes": "512x512", "type": tipo_512, "purpose": "maskable"},
        ],
    }, headers=SIN_CACHE)


class DatosEmpresa(BaseModel):
    nombre: str = Field(max_length=120)
    nombre_corto: str = Field("", max_length=15)
    ruc: str = Field("", max_length=20)
    direccion: str = Field("", max_length=200)
    telefono: str = Field("", max_length=40)


class LogoEmpresa(BaseModel):
    imagen: str = Field(max_length=3_000_000)
    fondo: str = "claro"
    # Íconos del celular, generados en el navegador a partir del logo: {"64": "...", "180": ..., "192": ..., "512": ...}
    iconos: dict[str, str] = {}


def limpiar_empresa(datos: DatosEmpresa) -> dict:
    limpio = {c: getattr(datos, c).strip() for c in ("nombre", "nombre_corto", "ruc", "direccion", "telefono")}
    if not limpio["nombre"]:
        raise HTTPException(400, "El nombre de la empresa es obligatorio")
    if limpio["ruc"] and not (limpio["ruc"].isdigit() and len(limpio["ruc"]) == 11):
        raise HTTPException(400, "El RUC debe tener 11 números")
    return limpio


def aplicar_logo(e: Empresa, datos: LogoEmpresa):
    if datos.fondo not in FONDOS_LOGO:
        raise HTTPException(400, "Fondo del logo no válido")
    e.logo, e.logo_tipo = decodificar_imagen(datos.imagen)
    e.logo_fondo = datos.fondo
    for tam in ICONOS_DEFECTO:
        texto = datos.iconos.get(str(tam))
        if texto:
            imagen, tipo = decodificar_imagen(texto)
            if tipo != "image/png":
                raise HTTPException(400, "Los íconos deben ser PNG")
            setattr(e, f"icono_{tam}", imagen)
    e.actualizado = datetime.now()


def datos_empresa_admin(db: Session) -> dict:
    e = db.get(Empresa, 1)
    base = datos_marca(db)
    if not e:
        return {**base, "ruc": "", "direccion": "", "telefono": ""}
    return {**base, "nombre": e.nombre, "nombre_corto": e.nombre_corto, "ruc": e.ruc,
            "direccion": e.direccion, "telefono": e.telefono, "logo_fondo": e.logo_fondo}


@app.get("/empresa")
def ver_empresa(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return datos_empresa_admin(db)


@app.put("/empresa")
def guardar_empresa(datos: DatosEmpresa, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    limpio = limpiar_empresa(datos)
    lic = licencia.estado()
    if lic["valida"]:   # no se pueden cambiar: están en la licencia
        limpio["nombre"], limpio["ruc"] = lic["empresa"], lic["ruc"]
    e = db.get(Empresa, 1) or Empresa(id=1)
    cambios = diferencias({c: getattr(e, c, None) for c in limpio}, limpio,
                          {"nombre": "nombre", "nombre_corto": "nombre corto", "ruc": "RUC",
                           "direccion": "dirección", "telefono": "teléfono"})
    if cambios:
        registrar(db, admin, "empresa", "Cambió los datos de la empresa. " + "; ".join(cambios))
    for campo, valor in limpio.items():
        setattr(e, campo, valor)
    e.actualizado = datetime.now()
    db.add(e)
    db.commit()
    return datos_empresa_admin(db)


@app.put("/empresa/logo")
def guardar_logo(datos: LogoEmpresa, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    e = db.get(Empresa, 1)
    if not e or not e.nombre:
        raise HTTPException(400, "Primero guarda el nombre de la empresa")
    aplicar_logo(e, datos)
    registrar(db, admin, "empresa", f"Cambió el logo de la empresa (fondo {datos.fondo})")
    db.commit()
    return datos_empresa_admin(db)


@app.delete("/empresa/logo")
def quitar_logo(db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    e = db.get(Empresa, 1)
    if e:
        registrar(db, admin, "empresa", "Quitó el logo de la empresa")
        e.logo = e.icono_64 = e.icono_180 = e.icono_192 = e.icono_512 = None
        e.logo_tipo = ""
        e.actualizado = datetime.now()
        db.commit()
    return datos_empresa_admin(db)


# ---------- Licencia ----------
@app.get("/activar")
def pagina_activar():
    return pagina("activar.html")


@app.get("/manual")
def pagina_manual():
    """Manual de uso: público, para leerlo incluso antes de activar o de entrar."""
    return pagina("manual.html")


@app.get("/version")
def ver_version():
    """Público: con esto la pantalla (y el actualizador) saben qué versión está funcionando."""
    return {"version": version_app(), "nombre": actualizacion.nombre_actual()}


# ---------- Actualizaciones (solo administrador) ----------
def puerto_actual() -> int:
    if "--puerto" in sys.argv[:-1]:
        try:
            return int(sys.argv[sys.argv.index("--puerto") + 1])
        except ValueError:
            pass
    archivo = RUTA_BD.parent / "puerto.txt"
    try:
        return int(archivo.read_text().strip()) if archivo.exists() else 8000
    except ValueError:
        return 8000


def apagar_pronto() -> None:
    """Se apaga un momento después de responder; el actualizador cambia las carpetas y lo vuelve a abrir."""
    asyncio.get_running_loop().call_later(1.5, os._exit, 0)


@app.get("/actualizacion")
def estado_actualizacion(_: Usuario = Depends(solo_admin)):
    return {"version": version_app(), "nombre": actualizacion.nombre_actual(),
            "instalada": actualizacion.raiz_instalada() is not None,
            "ultima": actualizacion.leer_estado(RUTA_BD.parent)}


class PaqueteActualizacion(BaseModel):
    nombre: str = Field(max_length=200)
    archivo: str = Field(max_length=56_000_000)     # base64
    confirmar: bool = False                          # False = solo revisar


@app.post("/actualizacion")
async def aplicar_actualizacion(datos: PaqueteActualizacion, db: Session = Depends(get_db),
                                admin: Usuario = Depends(solo_admin)):
    texto = datos.archivo.split(",", 1)[1] if datos.archivo[:100].count(",") else datos.archivo
    try:
        contenido = base64.b64decode(texto, validate=True)
        manifiesto, paquete = actualizacion.leer_paquete(contenido)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "No se pudo leer el archivo")
    except actualizacion.PaqueteInvalido as e:
        raise HTTPException(400, str(e))
    raiz = actualizacion.raiz_instalada()
    motivo = actualizacion.revisar(manifiesto)
    if not motivo and not raiz:
        motivo = "Solo se puede actualizar la versión instalada (esta es una copia de desarrollo)"
    resumen = {"actual": version_app(), "nombre_actual": actualizacion.nombre_actual(),
               "nueva": manifiesto["version"], "nombre_nuevo": manifiesto.get("nombre", ""), "fecha": manifiesto.get("fecha"),
               "novedades": manifiesto.get("novedades", ""), "motivo": motivo}
    if not datos.confirmar:
        return resumen
    if motivo:
        raise HTTPException(400, motivo)
    try:
        await asyncio.to_thread(respaldo.hacer_respaldo, f"antes-de-la-version-{manifiesto['version']}")
    except Exception as e:
        raise HTTPException(500, f"No se pudo hacer la copia de seguridad previa: {e}. No se actualizó nada.")
    try:
        await asyncio.to_thread(actualizacion.preparar, paquete, manifiesto, raiz)
        actualizacion.lanzar_actualizador(raiz, RUTA_BD.parent, puerto_actual(), manifiesto["version"], version_app(),
                                          manifiesto.get("nombre", ""), actualizacion.nombre_actual())
    except Exception as e:
        raise HTTPException(500, f"No se pudo preparar la actualización: {e}. No se actualizó nada.")
    antes = actualizacion.texto_version(version_app(), actualizacion.nombre_actual())
    despues = actualizacion.texto_version(manifiesto["version"], manifiesto.get("nombre", ""))
    registrar(db, admin, "actualizacion", f"Actualizó la app de la versión {antes} a la {despues}")
    db.commit()
    print(f"Actualizando a la versión {manifiesto['version']}: el inventario se reinicia")
    apagar_pronto()
    return {**resumen, "reiniciando": True}


@app.get("/licencia")
def ver_licencia():
    """Público: lo usa la pantalla de activación (sin datos privados)."""
    return licencia.estado()


class ClaveLicencia(BaseModel):
    clave: str = Field(max_length=2000)


@app.post("/licencia")
def activar_licencia(datos: ClaveLicencia, request: Request, db: Session = Depends(get_db)):
    actual = licencia.estado()
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    # Para cambiar una licencia que ya funciona hace falta ser administrador
    if actual["valida"] and hay_usuarios(db) and not (usuario and usuario.rol == "admin"):
        raise HTTPException(403, "Solo un administrador puede cambiar la licencia")
    try:
        nuevos = licencia.guardar(datos.clave)
    except licencia.LicenciaInvalida as e:
        raise HTTPException(400, str(e))
    aplicar_licencia(db)
    if usuario:
        registrar(db, usuario, "ajustes", f"Activó la licencia de {nuevos['empresa']}" +
                  (f" (demostración hasta el {date.fromisoformat(nuevos['vence']):%d/%m/%Y})" if nuevos.get("vence") else ""))
        db.commit()
    return licencia.estado()


# ---------- Primer uso: si no hay usuarios, se configura la empresa y el administrador ----------
class ConfiguracionInicial(BaseModel):
    empresa: DatosEmpresa
    nombre: str = Field(max_length=100)      # del administrador
    username: str = Field(max_length=50)
    clave: str = Field(max_length=200)
    logo: LogoEmpresa | None = None


def hay_usuarios(db: Session) -> bool:
    return bool(db.scalar(select(func.count(Usuario.id))))


@app.get("/bienvenida")
def pagina_bienvenida(db: Session = Depends(get_db)):
    if hay_usuarios(db):
        return RedirectResponse("/login")
    return pagina("bienvenida.html")


@app.post("/configuracion-inicial")
def configuracion_inicial(datos: ConfiguracionInicial, response: Response, db: Session = Depends(get_db)):
    bloquear_escritura(db)   # dos personas no pueden configurar la app a la vez
    if hay_usuarios(db):
        raise HTTPException(409, "La app ya está configurada. Inicia sesión.")
    empresa = limpiar_empresa(datos.empresa)
    lic = licencia.estado()
    if lic["valida"]:
        empresa["nombre"], empresa["ruc"] = lic["empresa"], lic["ruc"]
    username, nombre = limpiar_usuario(datos.username, datos.nombre, "admin")
    validar_clave(datos.clave)
    e = db.get(Empresa, 1) or Empresa(id=1)
    for campo, valor in empresa.items():
        setattr(e, campo, valor)
    if datos.logo:
        aplicar_logo(e, datos.logo)
    e.actualizado = datetime.now()
    db.add(e)
    admin = Usuario(username=username, nombre=nombre, clave_hash=hashear_clave(datos.clave), rol="admin")
    db.add(admin)
    db.flush()
    token = nuevo_token()
    db.add(Sesion(token=token, usuario_id=admin.id))
    registrar(db, admin, "empresa", f"Configuró la app por primera vez para {empresa['nombre']}")
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=int(DURACION_SESION.total_seconds()))
    return {"nombre": nombre, "username": username}


@app.get("/sw.js")
def service_worker():
    # Se sirve desde la raíz para que pueda atender todas las páginas de la app
    return FileResponse(BASE_DIR / "static" / "recursos" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon(db: Session = Depends(get_db)):
    return icono_marca(64, db)


@app.get("/login")
def pagina_login(db: Session = Depends(get_db)):
    if not hay_usuarios(db):
        return RedirectResponse("/bienvenida")
    return pagina("login.html")


@app.get("/")
def inicio(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("index.html")


@app.get("/historial")
def pagina_historial(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("historial.html")


@app.get("/reportes")
def pagina_reportes(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("reportes.html")


@app.get("/resumen")
def pagina_resumen(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("resumen.html")


@app.get("/reporte")
def pagina_reporte(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("reporte.html")


@app.get("/compras")
def pagina_proveedores(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("proveedores.html")


@app.get("/conteo")
def pagina_conteo(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("conteo.html")


@app.get("/admin")
def pagina_admin(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("admin.html")


# ---------- Sesión ----------
@app.post("/login")
def login(datos: Credenciales, request: Request, response: Response, db: Session = Depends(get_db)):
    username = datos.username.strip().lower()
    reservar_intento(db, username, request.client.host if request.client else "")
    usuario = db.scalar(select(Usuario).where(Usuario.username == username))
    if (not usuario or not usuario.activo
            or not verificar_clave(datos.clave, usuario.clave_hash)):
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    desbloquear(db, username)
    # Las sesiones vencidas ya no sirven: se borran para que no se acumulen
    db.execute(delete(Sesion).where(Sesion.creada < datetime.now() - DURACION_SESION))
    db.execute(delete(Sesion).where(func.coalesce(Sesion.ultima_actividad, Sesion.creada) < datetime.now() - INACTIVIDAD))

    token = nuevo_token()
    db.add(Sesion(token=token, usuario_id=usuario.id))
    db.commit()
    response.set_cookie(
        COOKIE, token, httponly=True, samesite="lax",
        max_age=int(DURACION_SESION.total_seconds()),
    )
    return {"nombre": usuario.nombre, "rol": usuario.rol}


@app.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        sesion = db.get(Sesion, token)
        if sesion:
            db.delete(sesion)
            db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/me")
def quien_soy(usuario: Usuario = Depends(usuario_actual)):
    return {"username": usuario.username, "nombre": usuario.nombre, "rol": usuario.rol,
            "inactividad_minutos": round(INACTIVIDAD.total_seconds() / 60, 2),
            "dias_atras": DIAS_ATRAS}   # la pantalla usa el mismo límite que valida el servidor


@app.post("/me/clave")
def cambiar_mi_clave(
    datos: CambioClave, request: Request, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    if not verificar_clave(datos.actual, usuario.clave_hash):
        raise HTTPException(400, "La contraseña actual no es correcta")
    validar_clave(datos.nueva)
    usuario.clave_hash = hashear_clave(datos.nueva)
    cerrar_otras_sesiones(db, usuario.id, conservar=request.cookies.get(COOKIE))
    registrar(db, usuario, "usuario", "Cambió su propia contraseña")
    db.commit()
    return {"ok": True}


# ---------- Usuarios (solo administrador) ----------
@app.get("/usuarios")
def listar_usuarios(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return [
        {"id": u.id, "username": u.username, "nombre": u.nombre,
         "rol": u.rol, "activo": u.activo}
        for u in db.scalars(select(Usuario).order_by(Usuario.id)).all()
    ]


@app.post("/usuarios")
def crear_usuario(
    datos: UsuarioNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    username, nombre = limpiar_usuario(datos.username, datos.nombre, datos.rol)
    validar_clave(datos.clave)
    if db.scalar(select(Usuario).where(Usuario.username == username)):
        raise HTTPException(400, "Ese usuario ya existe")
    db.add(Usuario(
        username=username, nombre=nombre,
        clave_hash=hashear_clave(datos.clave), rol=datos.rol,
    ))
    registrar(db, admin, "usuario", f"Creó el usuario {nombre} ({username}) como "
                                    f"{'administrador' if datos.rol == 'admin' else 'operario'}")
    db.commit()
    return {"ok": True}


@app.put("/usuarios/{usuario_id}")
def editar_usuario(
    usuario_id: int, datos: UsuarioEditado, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    usuario = db.get(Usuario, usuario_id)
    if not usuario:
        raise HTTPException(404, "Usuario no encontrado")
    username, nombre = limpiar_usuario(datos.username, datos.nombre, datos.rol)
    otro = db.scalar(select(Usuario).where(Usuario.username == username, Usuario.id != usuario_id))
    if otro:
        raise HTTPException(400, f"El usuario {username} ya lo usa {otro.nombre}")
    if usuario.id == admin.id and datos.rol != "admin":
        raise HTTPException(400, "No puedes quitarte a ti mismo el rol de administrador. "
                                 "Pídeselo a otro administrador.")
    cambios = diferencias({"username": usuario.username, "nombre": usuario.nombre, "rol": usuario.rol},
                          {"username": username, "nombre": nombre, "rol": datos.rol},
                          {"nombre": "nombre", "username": "usuario para entrar", "rol": "rol"})
    if cambios:
        registrar(db, admin, "usuario", f"Editó al usuario {usuario.nombre}. " + "; ".join(cambios))
    usuario.username, usuario.nombre, usuario.rol = username, nombre, datos.rol
    db.commit()
    return {"id": usuario.id, "username": username, "nombre": nombre, "rol": datos.rol}


@app.post("/usuarios/{usuario_id}/clave")
def cambiar_clave_usuario(
    usuario_id: int, datos: ClaveNueva, request: Request,
    db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin),
):
    usuario = db.get(Usuario, usuario_id)
    if not usuario:
        raise HTTPException(404, "Usuario no encontrado")
    validar_clave(datos.clave)
    usuario.clave_hash = hashear_clave(datos.clave)
    cerrar_otras_sesiones(db, usuario.id, conservar=request.cookies.get(COOKIE))
    desbloquear(db, usuario.username)
    registrar(db, admin, "usuario", f"Puso una contraseña nueva a {usuario.nombre} ({usuario.username})")
    db.commit()
    return {"ok": True}


@app.post("/usuarios/{usuario_id}/alternar")
def alternar_usuario(
    usuario_id: int, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    usuario = db.get(Usuario, usuario_id)
    if not usuario:
        raise HTTPException(404, "Usuario no encontrado")
    if usuario.id == admin.id:
        raise HTTPException(400, "No puedes desactivarte a ti mismo")
    usuario.activo = not usuario.activo
    registrar(db, admin, "usuario", f"{'Activó' if usuario.activo else 'Desactivó'} al usuario "
                                    f"{usuario.nombre} ({usuario.username})")
    db.commit()
    return {"activo": usuario.activo}


# ---------- Configuración de avisos por correo (solo administrador) ----------
class ConfigCorreo(BaseModel):
    activo: bool = False
    servidor: str = Field("smtp.gmail.com", max_length=100)
    puerto: int = Field(587, ge=1, le=65535)
    usuario: str = Field("", max_length=120)
    clave: str | None = Field(None, max_length=200)   # None = conservar la guardada
    destinatarios: str = Field("", max_length=1000)    # separados por coma
    enlace: str = Field("", max_length=200)


def parece_correo(texto: str) -> bool:
    usuario, _, dominio = texto.partition("@")
    return bool(usuario) and "." in dominio and " " not in texto


def config_publica(config: dict) -> dict:
    """La configuración sin la contraseña: nunca se envía al navegador."""
    publica = {k: v for k, v in config.items() if k != "clave"}
    publica["clave_guardada"] = bool(config["clave"])
    return publica


@app.get("/correo")
def ver_config_correo(_: Usuario = Depends(solo_admin)):
    return config_publica(correo.leer())


@app.put("/correo")
def guardar_config_correo(datos: ConfigCorreo, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    actual = correo.leer()
    destinatarios = [d.strip().lower() for d in datos.destinatarios.replace(";", ",").split(",") if d.strip()]
    for d in destinatarios:
        if not parece_correo(d):
            raise HTTPException(400, f"«{d}» no parece un correo válido")
    usuario = datos.usuario.strip().lower()
    if usuario and not parece_correo(usuario):
        raise HTTPException(400, "El correo que envía los avisos no es válido")
    clave = actual["clave"] if datos.clave is None else datos.clave.replace(" ", "")
    if datos.activo and not (usuario and clave and destinatarios and datos.servidor.strip()):
        raise HTTPException(400, "Para activar los avisos completa el servidor, el correo que envía, "
                                 "su contraseña de aplicación y al menos un destinatario")
    enlace = datos.enlace.strip()
    if enlace and not enlace.startswith(("http://", "https://")):
        enlace = "http://" + enlace
    correo.guardar({**actual, "activo": datos.activo, "servidor": datos.servidor.strip(), "puerto": datos.puerto,
                    "usuario": usuario, "clave": clave, "destinatarios": destinatarios, "enlace": enlace})
    registrar(db, admin, "ajustes", "Cambió los avisos por correo: " +
              (f"activos, se avisa a {', '.join(destinatarios)}" if datos.activo else "desactivados") +
              ("; cambió la contraseña de aplicación" if datos.clave is not None else ""))
    db.commit()
    return config_publica(correo.leer())


@app.post("/correo/prueba")
async def probar_correo(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """Envía la confirmación de que los avisos están activos, con el estado actual del inventario."""
    config = correo.leer()
    consulta, _stock, _estado = consulta_stock()
    filas = db.execute(consulta.where(Producto.activo.is_(True)).order_by(Producto.nombre)).all()
    alertas = sorted(
        ({"producto_id": p.id, "codigo": p.codigo, "producto": p.nombre, "estado": estado, "stock": stock,
          "stock_minimo": p.stock_minimo, "unidad": p.unidad}
         for p, stock, _u, estado in filas if estado in ALARMAS),
        key=lambda a: (a["estado"] != "agotado", a["producto"]))
    contenido = correo.correo_activacion(config["enlace"], {"productos": len(filas), "alertas": alertas})
    try:
        await asyncio.to_thread(correo.enviar, *contenido, config)
    except correo.ErrorCorreo as e:
        correo.anotar(str(e))
        raise HTTPException(400, str(e))
    correo.anotar(None)
    return {"ok": True, "destinatarios": config["destinatarios"]}


# ---------- Reporte de estado al proveedor (solo datos técnicos y de uso) ----------
DIAS_REPORTE = {"diaria": 1, "semanal": 7}
PALABRAS_ERROR = ("error", "no se pudo", "exception")
# Ruido que no es una falla de la app: alguien envió algo que no es una página web (por ejemplo, https:// al
# puerto http). El servidor lo rechaza bien, pero en Windows uvicorn además escribe una traza larga.
RUIDO_LOG = ("invalid http request", "localprotocolerror", "_proactorreadpipetransport", "traceback (most recent call")
# Hora de cada línea: «[30/11/2026 00:51] …» (arrancar.py) o la cabecera «--- 30/11/2026 00:51:18 arranca …»
HORA_LOG = re.compile(r"^(?:\[|--- )(\d{2}/\d{2}/\d{4} \d{2}:\d{2})")


def version_app() -> str:
    archivo = BASE_DIR / "version.txt"
    return archivo.read_text(encoding="utf-8").strip() if archivo.exists() else "copia de desarrollo"


# Los errores del registro, dichos para el cliente: qué pasó (por el comienzo de la línea) y por qué (por el detalle)
QUE_PASO = (
    ("no se pudo hacer el respaldo", "No se pudo guardar la copia de seguridad diaria"),
    ("no se pudo hacer la copia externa", "No se pudo guardar la copia fuera del equipo (USB, otro disco u otra PC)"),
    ("no se pudo avisar de los problemas de las copias", "No se pudo enviar por correo el aviso de problemas con las copias"),
    ("no se pudo enviar el reporte de estado", "No se pudo enviar el reporte de estado al proveedor"),
    ("no se pudo enviar el aviso por correo", "No se pudo enviar el aviso de stock por correo"),
    ("no se pudo aplicar la licencia", "No se pudo leer la licencia"),
    ("no se pudo asignar el almacén principal", "No se pudo marcar el almacén principal"),
    ("no se pudo abrir el nombre en la red en el firewall", "Windows no dejó abrir el nombre inventario.local en el firewall"),
    ("nombre en la red", "El nombre inventario.local dejó de responder un momento"),
    ("el inventario se detuvo por un error", "El inventario se detuvo por un error inesperado"),
)
POR_QUE = (
    (("winerror 10022", "winerror 10049", "winerror 10050", "winerror 10051", "winerror 10065", "network is unreachable"),
     "la PC estaba sin conexión a la red en ese momento; se recupera sola"),
    (("no space left", "winerror 112", "errno 28"), "el disco está lleno"),
    (("permission denied", "winerror 5]", "errno 13", "acceso denegado"), "Windows no dio permiso para usar la carpeta o el archivo"),
    (("winerror 32", "being used by another process", "otro proceso"), "el archivo lo estaba usando otro programa"),
    (("winerror 53", "winerror 67", "network path", "ruta de acceso de la red"), "no se pudo llegar a la otra PC de la red"),
    (("winerror 2]", "winerror 3]", "errno 2]", "no such file", "cannot find the path", "no puede encontrar"),
     "no se encontró la carpeta (puede ser un USB desconectado o una carpeta de red apagada)"),
    (("database is locked",), "la base de datos estaba ocupada en ese momento"),
    (("timed out", "timeout", "winerror 10060"), "la conexión tardó demasiado en responder"),
    (("connection refused", "winerror 10061", "getaddrinfo", "11001"), "no hubo internet o el servidor no respondió"),
    (("535", "authentication", "username and password not accepted"), "el correo o la contraseña de aplicación no son correctos"),
)
# Señales de un texto técnico (códigos, rutas, nombres de Python): eso no se le muestra al cliente
TECNICO = re.compile(r"[\[\]\\/_<>{}()=]|errno|winerror|error|exception|traceback|\d{3,}|\b[a-z]+\.[a-z]+\b", re.I)


def en_palabras(linea: str) -> str:
    """Una línea de error del registro, sin códigos: «No se pudo … : por qué.»"""
    baja = linea.lower()
    que = next((texto for clave, texto in QUE_PASO if baja.startswith(clave)), None)
    por_que = next((texto for claves, texto in POR_QUE if any(c in baja for c in claves)), None)
    if que is None:
        return "Ocurrió un error inesperado en la app" + (f": {por_que}" if por_que else "") + \
               ". El detalle técnico quedó en servidor.log, para soporte."
    if por_que is None:
        # Si el detalle ya está en palabras (los avisos de correo lo están), se deja; si es técnico, se quita
        detalle = linea.split(":", 1)[1].strip() if ":" in linea else ""
        detalle = detalle if not TECNICO.search(detalle) else detalle.split(":", 1)[0].strip()
        por_que = detalle[:1].lower() + detalle[1:].rstrip(".") if detalle and not TECNICO.search(detalle) else None
    return f"{que}: {por_que}." if por_que else f"{que}."


def errores_recientes(desde: datetime | None = None, maximo: int = 10, log: Path | None = None) -> list[str]:
    """Errores del registro del servidor (servidor.log, junto a la base) desde una fecha, sin el ruido.

    Una línea sin hora propia toma la de la última que la tenía (en registros viejos, la del arranque).
    Un error repetido sale una vez, con cuántas veces pasó."""
    log = log or RUTA_BD.parent / "servidor.log"
    if not log.exists():
        return []
    try:
        lineas = log.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]
    except OSError:
        return []
    hora, vistos = None, {}
    for linea in lineas:
        m = HORA_LOG.match(linea)
        if m:
            try:
                hora = datetime.strptime(m.group(1), "%d/%m/%Y %H:%M")
            except ValueError:
                pass
            linea = linea[m.end():].lstrip("] ")
        if desde and (hora is None or hora < desde):
            continue
        baja = linea.lower()
        if not any(p in baja for p in PALABRAS_ERROR) or any(r in baja for r in RUIDO_LOG):
            continue
        texto = en_palabras(linea.strip())
        vistos[texto] = vistos.pop(texto, 0) + 1   # al final: el orden queda por la última vez que pasó
    return [t if n == 1 else f"{t} Pasó {n} veces." for t, n in vistos.items()][-maximo:]


def datos_reporte_estado(db: Session, dias: int) -> dict:
    """Lo que lleva el reporte. Nunca nombres de productos, cantidades, costos ni precios."""
    ahora = datetime.now()
    desde = ahora - timedelta(days=dias)
    lic = licencia.estado()
    marca = datos_marca(db)
    si_no = lambda v: "sí" if v else "no"

    if lic["valida"]:
        texto_lic = (f"demostración, vence el {date.fromisoformat(lic['vence']):%d/%m/%Y} ({lic['dias_restantes']} días)"
                     if lic.get("vence") else "permanente")
        lic_alerta = bool(lic.get("vence")) and lic["dias_restantes"] <= 7
    else:
        texto_lic, lic_alerta = (lic["mensaje"] or "sin licencia"), licencia.requerida()
    horas_funcionando = (ahora - INICIO).total_seconds() / 3600
    empresa = [
        ("Empresa", marca["nombre"] + (f" · RUC {lic['ruc']}" if lic.get("ruc") else ""), False),
        ("Licencia", texto_lic, lic_alerta),
        ("Código de la PC", lic["equipo"], False),
        ("Versión de la app", actualizacion.texto_version(version_app(), actualizacion.nombre_actual()), False),
        ("Funcionando desde", f"{INICIO:%d/%m/%Y %H:%M} ({horas_funcionando / 24:.1f} días)" if horas_funcionando >= 24
         else f"{INICIO:%d/%m/%Y %H:%M}", False),
    ]

    vigentes = select(func.count(Movimiento.id)).where(Movimiento.fecha >= desde, VIGENTE, Movimiento.origen_id.is_(None),
                                                       NO_TRASLADO)
    entradas = db.scalar(vigentes.where(Movimiento.cantidad > 0)) or 0
    salidas = db.scalar(vigentes.where(Movimiento.cantidad < 0)) or 0
    anulados = db.scalar(select(func.count(Movimiento.id)).where(Movimiento.anulado_fecha >= desde)) or 0
    conteos = db.scalar(select(func.count(Registro.id)).where(Registro.fecha >= desde, Registro.tipo == "conteo")) or 0
    quienes = db.scalar(select(func.count(func.distinct(Movimiento.usuario_id))).where(Movimiento.fecha >= desde)) or 0
    ultimo = db.scalar(select(func.max(Movimiento.fecha)))
    consulta, _s, _e = consulta_stock()
    estados = [estado for _p, _st, _u, estado in db.execute(consulta.where(Producto.activo)).all()]
    uso = [
        ("Movimientos registrados", f"{entradas + salidas} ({entradas} entradas, {salidas} salidas)", entradas + salidas == 0),
        ("Personas que registraron", quienes, False),
        ("Movimientos anulados", anulados, False),
        ("Conteos físicos aplicados", conteos, False),
        ("Último movimiento", f"{ultimo:%d/%m/%Y %H:%M}" if ultimo else "ninguno", False),
        ("Usuarios activos", db.scalar(select(func.count(Usuario.id)).where(Usuario.activo)) or 0, False),
        ("Productos activos", len(estados), False),
        ("Productos bajo el mínimo / agotados", f"{estados.count('bajo')} / {estados.count('agotado')}", False),
    ]

    copias = respaldo.copias()
    ultima = respaldo.ultimo_respaldo()
    horas = (ahora - ultima).total_seconds() / 3600 if ultima else None
    externa = respaldo.leer_externa()
    libre = respaldo.espacio_libre()
    tam = RUTA_BD.stat().st_size / 1_048_576 if RUTA_BD.exists() else 0
    en_onedrive = "onedrive" in str(respaldo.carpeta_respaldos()).lower()
    seguridad = [
        ("Última copia de seguridad", f"{ultima:%d/%m/%Y %H:%M} (hace {horas:.0f} h)" if ultima else "ninguna",
         horas is None or horas > 30),
        ("Copias guardadas", len(copias), False),
        ("Copias en OneDrive", si_no(en_onedrive), False),
        ("Copia fuera del equipo", externa["carpeta"] or "no configurada", not externa["carpeta"]),
        ("Tamaño de la base de datos", f"{tam:.1f} MB", False),
        ("Espacio libre en el disco", f"{libre / 1024 ** 3:.1f} GB" if libre is not None else "desconocido",
         libre is not None and libre < respaldo.POCO_ESPACIO),
    ] + [("Problema", texto, True) for texto in respaldo.problemas()]
    config = correo.leer()
    avisos = [("Avisos de stock por correo", "activos" if config["activo"] else "desactivados", False)]
    if config["ultimo_error"]:
        avisos.append(("Último error de correo", en_palabras("No se pudo enviar el aviso por correo: " + config["ultimo_error"]), True))
    periodo = "últimas 24 horas" if dias == 1 else f"últimos {dias} días"
    return {"empresa": marca["nombre"], "periodo": periodo,
            "secciones": [("La app", empresa), (f"Uso ({periodo})", uso), ("Copias de seguridad", seguridad),
                          ("Correo", avisos)],
            "errores": errores_recientes(desde)}


def config_reporte() -> dict:
    c = correo.leer()
    lic = licencia.estado()
    return {"activo": c["reporte_activo"], "destino": c["reporte_destino"] or lic.get("soporte", ""),
            "frecuencia": c["reporte_frecuencia"], "ultimo": c["reporte_ultimo"], "error": c["reporte_error"],
            "correo_listo": bool(c["usuario"] and c["clave"]), "soporte_licencia": lic.get("soporte", "")}


def enviar_reporte(db: Session) -> None:
    """Envía el reporte ahora. Lanza correo.ErrorCorreo si falla (y queda anotado)."""
    c = correo.leer()
    if not c["reporte_destino"]:
        raise correo.ErrorCorreo("Falta el correo del proveedor")
    contenido = correo.correo_reporte(datos_reporte_estado(db, DIAS_REPORTE.get(c["reporte_frecuencia"], 7)))
    try:
        correo.enviar(*contenido, {**c, "destinatarios": [c["reporte_destino"]]})
    except correo.ErrorCorreo as e:
        correo.guardar({**correo.leer(), "reporte_error": f"{datetime.now():%d/%m/%Y %H:%M}: {e}"})
        raise
    correo.guardar({**correo.leer(), "reporte_ultimo": datetime.now().isoformat(timespec="minutes"), "reporte_error": None})


def toca_reporte(c: dict, ahora: datetime) -> bool:
    if not c["reporte_activo"] or not c["reporte_destino"]:
        return False
    if not c["reporte_ultimo"]:
        return True
    dias = DIAS_REPORTE.get(c["reporte_frecuencia"], 7)
    return ahora - datetime.fromisoformat(c["reporte_ultimo"]) >= timedelta(days=dias) - timedelta(hours=1)


def enviar_reporte_si_toca() -> None:
    if not toca_reporte(correo.leer(), datetime.now()):
        return
    with SessionLocal() as db:
        try:
            enviar_reporte(db)
        except correo.ErrorCorreo as e:
            print(f"No se pudo enviar el reporte de estado: {e}")


class ConfigReporte(BaseModel):
    activo: bool = False
    destino: str = Field("", max_length=120)
    frecuencia: str = "semanal"


@app.get("/reporte-estado")
def ver_reporte_estado(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """La configuración y EXACTAMENTE lo que se enviaría ahora, para que el cliente lo vea."""
    c = correo.leer()
    return {**config_reporte(), "vista": datos_reporte_estado(db, DIAS_REPORTE.get(c["reporte_frecuencia"], 7))}


@app.put("/reporte-estado")
def guardar_reporte_estado(datos: ConfigReporte, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    destino = datos.destino.strip().lower()
    if destino and not parece_correo(destino):
        raise HTTPException(400, "El correo del proveedor no es válido")
    if datos.frecuencia not in DIAS_REPORTE:
        raise HTTPException(400, "La frecuencia debe ser semanal o diaria")
    c = correo.leer()
    if datos.activo and not destino:
        raise HTTPException(400, "Escribe el correo de tu proveedor")
    if datos.activo and not (c["usuario"] and c["clave"]):
        raise HTTPException(400, "Primero configura «Avisos por correo»: el reporte sale desde ese mismo correo")
    if (datos.activo, destino, datos.frecuencia) != (c["reporte_activo"], c["reporte_destino"], c["reporte_frecuencia"]):
        registrar(db, admin, "ajustes", ("Activó" if datos.activo else "Desactivó") +
                  f" el reporte de estado al proveedor ({destino or 'sin correo'}, {datos.frecuencia})")
        db.commit()
    correo.guardar({**c, "reporte_activo": datos.activo, "reporte_destino": destino, "reporte_frecuencia": datos.frecuencia})
    return config_reporte()


@app.post("/reporte-estado/enviar")
async def enviar_reporte_ahora(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    try:
        await asyncio.to_thread(enviar_reporte, db)
    except correo.ErrorCorreo as e:
        raise HTTPException(400, str(e))
    return config_reporte()


# ---------- Dirección para conectar los celulares ----------
def ip_local() -> str | None:
    """IP de esta PC en la red del local (la que usan los celulares). No envía nada a internet."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            return None if ip.startswith(("127.", "169.254.")) else ip
    except OSError:
        return None


@app.get("/red")
def direccion_red(request: Request, _: Usuario = Depends(solo_admin)):
    puerto = request.url.port or 80
    ip = ip_local()
    return {"celulares": f"http://{ip}:{puerto}" if ip else None, "esta_pc": f"http://localhost:{puerto}",
            "nombre": nombre_red.direccion(puerto)}


# Se descarga desde Ajustes y se abre en cada PC: crea en el escritorio el acceso "Inventario",
# que abre la app del servidor en su propia ventana (Edge o Chrome en modo aplicación).
# Solo letras sin tildes: cmd.exe no las muestra bien.
ACCESO_PC_BAT = r'''@echo off
rem Crea en el escritorio el acceso "Inventario": abre el inventario de la empresa en su propia ventana.
setlocal
set "URL=__URL__"
set "CARPETA=%LOCALAPPDATA%\InventarioGVA"
set "ESCRITORIO=%~1"
if "%ESCRITORIO%"=="" for /f "usebackq delims=" %%d in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set "ESCRITORIO=%%d"
if not exist "%CARPETA%" mkdir "%CARPETA%"
powershell -NoProfile -Command "try { Invoke-WebRequest ($env:URL + 'recursos/inventario.ico') -OutFile ($env:CARPETA + '\inventario.ico') -UseBasicParsing } catch { }"
set "NAV="
for %%n in ("%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe") do if not defined NAV if exist %%n set "NAV=%%~n"
if not defined NAV goto sin_navegador
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:ESCRITORIO + '\Inventario.lnk'); $s.TargetPath = $env:NAV; $s.Arguments = '--app=' + $env:URL; $s.IconLocation = $env:CARPETA + '\inventario.ico'; $s.Description = 'Inventario'; $s.Save()"
echo.
echo  Listo. En el escritorio tienes el acceso "Inventario".
echo  Abre el inventario de la empresa (%URL%) en su propia ventana.
echo.
if "%~1"=="" start "" "%NAV%" --app=%URL%
if "%~1"=="" pause
exit /b 0
:sin_navegador
echo No se encontro Edge ni Chrome. Abre %URL% en el navegador.
if "%~1"=="" pause
exit /b 1
'''


def direccion_para_pcs(request: Request) -> str:
    """La dirección con la que las otras PC llegan a este servidor (no 'localhost')."""
    host = request.url.hostname or "localhost"
    if host in ("localhost", "127.0.0.1", "::1"):
        host = ip_local() or host
    return f"http://{host}:{request.url.port or 80}/"


@app.get("/acceso-pc")
def descargar_acceso_pc(request: Request, _: Usuario = Depends(usuario_actual)):
    texto = ACCESO_PC_BAT.replace("__URL__", direccion_para_pcs(request))
    return Response(texto.replace("\n", "\r\n").encode("ascii"), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="Crear acceso Inventario.bat"',
                             "Cache-Control": "no-store"})


# ---------- Respaldos (solo administrador) ----------
def estado_respaldos() -> dict:
    lista = respaldo.copias()
    ultimo = respaldo.ultimo_respaldo()
    externa = respaldo.leer_externa()
    libre = respaldo.espacio_libre()
    fecha = lambda iso: datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M") if iso else None
    return {
        "carpeta": str(respaldo.carpeta_respaldos()),
        "cantidad": len(lista),
        "ultimo": ultimo.strftime("%d/%m/%Y %H:%M") if ultimo else None,
        "horas": round((datetime.now() - ultimo).total_seconds() / 3600, 1) if ultimo else None,
        "externa": {
            "carpeta": externa["carpeta"],
            "ultimo_ok": fecha(externa["ultimo_ok"]),
            "error": externa["ultimo_error"],
            "error_desde": fecha(externa["error_desde"]),
            # En el mismo disco no protege si el disco se malogra
            "mismo_disco": bool(externa["carpeta"]) and respaldo.mismo_disco(Path(externa["carpeta"]), RUTA_BD.parent),
        },
        "espacio_libre_gb": round(libre / 1024 ** 3, 1) if libre is not None else None,
        "poco_espacio": libre is not None and libre < respaldo.POCO_ESPACIO,
        "problemas": respaldo.problemas(),
    }


def avisar_problemas_copias() -> None:
    """Si la copia externa falla hace un día o queda poco disco, avisa por correo (una vez por día)."""
    problemas = respaldo.problemas()
    config = correo.leer()
    if not problemas or not config["activo"]:
        return
    externa = respaldo.leer_externa()
    hoy = date.today().isoformat()
    if externa["aviso_enviado"] == hoy:
        return
    correo.enviar(*correo.correo_problemas_copias(problemas, config["enlace"]), config=config)
    externa["aviso_enviado"] = hoy
    respaldo.guardar_externa(externa)


class CopiaExterna(BaseModel):
    carpeta: str = Field(default="", max_length=300)


@app.put("/respaldos/externa")
async def configurar_copia_externa(datos: CopiaExterna, db: Session = Depends(get_db),
                                   admin: Usuario = Depends(solo_admin)):
    """Carpeta en otro disco, USB o PC donde se duplica cada copia. Vacía = desactivar."""
    if not datos.carpeta.strip():
        respaldo.guardar_externa({})
        registrar(db, admin, "copias", "Quitó la copia fuera del equipo")
        db.commit()
        return estado_respaldos()
    try:
        carpeta = await asyncio.to_thread(respaldo.validar_carpeta, datos.carpeta)
    except ValueError as e:
        raise HTTPException(400, str(e))
    respaldo.guardar_externa({"carpeta": str(carpeta)})
    registrar(db, admin, "copias", f"Configuró la copia fuera del equipo en {carpeta}")
    db.commit()
    try:
        await asyncio.to_thread(respaldo.copiar_externa)   # la primera copia, ya mismo
    except OSError:
        pass   # el error queda anotado y se muestra en la pantalla
    return estado_respaldos()


@app.get("/respaldos")
def ver_respaldos(_: Usuario = Depends(solo_admin)):
    return estado_respaldos()


@app.post("/respaldos")
async def respaldar_ahora(db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    try:
        ruta = await asyncio.to_thread(respaldo.hacer_respaldo)
    except Exception as e:
        raise HTTPException(500, f"No se pudo hacer el respaldo: {e}")
    registrar(db, admin, "copias", f"Hizo una copia de seguridad ({ruta.name})")
    db.commit()
    try:
        await asyncio.to_thread(respaldo.copiar_externa, ruta)
    except OSError:
        pass   # queda anotado: la pantalla muestra el error de la copia externa
    return estado_respaldos()


ETIQUETAS_COPIA = {"antes-de-restaurar": "Antes de restaurar", "antes-de-actualizar": "Antes de actualizar la app"}


def copia_por_nombre(archivo: str) -> Path:
    """Solo se aceptan copias de la carpeta de respaldos, por su nombre exacto."""
    for ruta in respaldo.copias():
        if ruta.name == archivo:
            return ruta
    raise HTTPException(404, "No se encontró esa copia. Recarga la página.")


@app.get("/respaldos/lista")
def lista_respaldos(_: Usuario = Depends(solo_admin)):
    resultado = []
    for ruta in reversed(respaldo.copias()):
        fecha = datetime.fromtimestamp(ruta.stat().st_mtime)
        etiqueta = next((t for clave, t in ETIQUETAS_COPIA.items() if clave in ruta.stem), "")
        resultado.append({"archivo": ruta.name, "fecha": fecha.strftime("%d/%m/%Y %H:%M"),
                          "tamano_kb": round(ruta.stat().st_size / 1024), "etiqueta": etiqueta,
                          **respaldo.resumen_copia(ruta)})
    return resultado


class Restauracion(BaseModel):
    archivo: str = Field(max_length=200)
    clave: str = Field(max_length=200)   # la del administrador, para confirmar


@app.post("/respaldos/restaurar")
async def restaurar_respaldo(datos: Restauracion, request: Request, db: Session = Depends(get_db),
                             admin: Usuario = Depends(solo_admin)):
    """Vuelve la base al estado de una copia. Antes guarda una copia del estado actual."""
    if not verificar_clave(datos.clave, admin.clave_hash):
        raise HTTPException(400, "La contraseña no es correcta")
    ruta = copia_por_nombre(datos.archivo)
    resumen = respaldo.resumen_copia(ruta)
    if not resumen["ok"]:
        raise HTTPException(400, "Esa copia está dañada o no es una base del inventario. Elige otra.")
    if not resumen["usuarios"]:
        raise HTTPException(400, "Esa copia no tiene usuarios: nadie podría entrar. Elige otra.")
    fecha_copia = datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
    yo = {"username": admin.username, "nombre": admin.nombre}
    token = request.cookies.get(COOKIE)
    db.rollback()
    db.close()   # que esta conexión no estorbe a la restauración

    try:
        previa = await asyncio.to_thread(respaldo.hacer_respaldo, "antes-de-restaurar", False)
        engine.dispose()   # cierra las conexiones abiertas a la base actual
        await asyncio.to_thread(respaldo.restaurar, ruta)
    except Exception as e:
        raise HTTPException(500, f"No se pudo restaurar: {e}")
    engine.dispose()
    # La copia puede ser de una versión anterior de la app: se completa su estructura
    Base.metadata.create_all(engine)
    if columnas_faltantes():
        actualizar_esquema()
    migrar()   # la copia trae su propio número de migración (el de cuando se hizo)
    preparar_stock()
    asignar_almacen_principal()
    alertas_pendientes.clear()

    sigue_dentro = False
    with SessionLocal() as nueva:
        # Las sesiones que venían en la copia no valen: todos vuelven a entrar (así no revive
        # ninguna sesión que se cerró después de la copia)
        nueva.execute(delete(Sesion).where(Sesion.token != (token or "")))
        quien = nueva.scalar(select(Usuario).where(Usuario.username == yo["username"]))
        if quien and quien.activo and quien.rol == "admin" and token:
            # Quien restauró sigue con su sesión, aunque en la copia no existiera
            if not nueva.get(Sesion, token):
                nueva.add(Sesion(token=token, usuario_id=quien.id))
            sigue_dentro = True
        registrar(nueva, quien, "copias", f"Restauró la copia del {fecha_copia} ({ruta.name}). "
                                          f"El estado anterior quedó guardado en {previa.name}")
        nueva.commit()
    await gestor.avisar({"evento": "restaurado"})
    return {"ok": True, "copia": fecha_copia, "previa": previa.name, "sigue_dentro": sigue_dentro}


# ---------- Productos y movimientos ----------
@app.post("/productos")
async def crear_producto(
    datos: ProductoNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    limpio = limpiar_producto(datos)
    existe = db.scalar(select(Producto).where(Producto.codigo == limpio["codigo"]))
    if existe:
        extra = " (está desactivado; puedes reactivarlo)" if not existe.activo else ""
        raise HTTPException(400, f"El código {limpio['codigo']} ya lo usa {existe.nombre}{extra}")
    if "proveedor_id" in datos.model_fields_set:
        limpio["proveedor_id"] = proveedor_valido(db, datos.proveedor_id)
    producto = Producto(**limpio)
    db.add(producto)
    registrar(db, admin, "producto", f"Creó el producto {producto.codigo} {producto.nombre}")
    db.commit()
    db.refresh(producto)
    await gestor.avisar({"evento": "producto_nuevo", "producto_id": producto.id})
    return {"id": producto.id, "codigo": producto.codigo,
            "nombre": producto.nombre, "stock": 0}


@app.put("/productos/{producto_id}")
async def editar_producto(
    producto_id: int, datos: ProductoNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    limpio = limpiar_producto(datos)
    otro = db.scalar(select(Producto).where(
        Producto.codigo == limpio["codigo"], Producto.id != producto_id))
    if otro:
        raise HTTPException(400, f"El código {limpio['codigo']} ya lo usa {otro.nombre}")
    if "proveedor_id" in datos.model_fields_set:
        limpio["proveedor_id"] = proveedor_valido(db, datos.proveedor_id)
    if producto.usa_lotes and limpio.get("usa_lotes") is False:
        con_stock = [l for l in lotes_con_stock(db, producto) if l["id"]]
        if con_stock:
            raise HTTPException(400, f"No se pueden quitar los lotes: todavía hay stock en {len(con_stock)} "
                                     f"{'lote' if len(con_stock) == 1 else 'lotes'}. Sácalo o ajústalo primero.")
    antes = datos_para_registro(db, producto)
    for campo, valor in limpio.items():
        setattr(producto, campo, valor)
    db.flush()
    cambios = diferencias(antes, datos_para_registro(db, producto), CAMPOS_PRODUCTO)
    if cambios:
        registrar(db, admin, "producto", f"Editó {producto.codigo} {producto.nombre}. " + "; ".join(cambios))
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto.id})
    return {"id": producto.id, **limpio}


# ---------- Importar y exportar productos con Excel ----------
# (clave, encabezado, ancho de columna)
COLUMNAS_EXCEL = [
    ("codigo", "Código", 14), ("nombre", "Nombre", 36), ("tipo", "Tipo", 20), ("unidad", "Unidad", 11),
    ("minimo", "Stock mínimo", 13), ("stock", "Stock actual", 13), ("costo", "Costo (S/)", 12),
    ("precio", "Precio (S/)", 12), ("proveedor", "Proveedor", 28),
]
NOMBRE_TIPO = {"insumo": "Insumo", "terminado": "Producto terminado"}
# Otros nombres de columna que se aceptan (sin tildes ni mayúsculas)
ALIAS_COLUMNA = {
    "codigo": "codigo", "cod": "codigo", "sku": "codigo", "item": "codigo",
    "nombre": "nombre", "producto": "nombre", "descripcion": "nombre", "articulo": "nombre",
    "tipo": "tipo", "unidad": "unidad", "unidad de medida": "unidad", "um": "unidad", "u m": "unidad",
    "stock minimo": "minimo", "minimo": "minimo",
    "stock actual": "stock", "stock": "stock", "stock inicial": "stock", "cantidad": "stock", "existencias": "stock",
    "costo": "costo", "costo s": "costo", "costo unitario": "costo", "costo unitario s": "costo",
    "precio": "precio", "precio s": "precio", "precio de venta": "precio", "precio venta": "precio",
    "precio de venta s": "precio", "proveedor": "proveedor", "proveedor habitual": "proveedor",
    "almacen": "almacen", "bodega": "almacen", "ubicacion": "almacen",
}
MAX_ARCHIVO = 5_000_000
MAX_FILAS_IMPORTAR = 5000
MOTIVO_INICIAL = MOTIVO_STOCK_INICIAL
INSTRUCCIONES_EXCEL = [
    "Cómo llenar la plantilla de productos",
    "",
    "• Una fila por producto, en la hoja «Productos». No cambies los títulos de la primera fila.",
    "• Código y Nombre son obligatorios. El código no se puede repetir (por ejemplo: INS-001, PT-015).",
    "• Tipo: «Insumo» (materia prima, envases, etiquetas…) o «Producto terminado». Si lo dejas vacío, será Insumo.",
    "• Unidad: kg, L, galón, unidad, caja… Si la dejas vacía, será «unidad».",
    "• Stock mínimo: cuando el stock baje de esta cantidad, la app avisa que hay que reponer.",
    "• Stock actual: lo que hay hoy en el almacén. Se registra como «inventario inicial».",
    "• Costo y Precio: en soles y por unidad. Solo los ve el administrador.",
    "• Proveedor: el nombre del proveedor habitual. Si todavía no está en la app, se crea.",
    "",
    "Si un código ya existe en la app, se actualizan sus datos y las celdas vacías no cambian nada.",
    "El stock de los productos que ya existen no se cambia desde aquí: para corregirlo usa «Conteo físico».",
    "",
    "Antes de guardar, la app te muestra qué va a hacer con cada fila. No se guarda nada hasta que confirmes.",
]


def normalizar(texto) -> str:
    """'Costo (S/)' → 'costo s': sin tildes, sin mayúsculas, sin signos."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", sin_tildes.lower()).strip()


def numero_excel(texto: str) -> float | None:
    """Acepta 12.5, 12,5, 1,234.50, 1.234,50 y S/ 12.50. Vacío = None."""
    t = texto.strip().replace("S/", "").replace("s/", "").replace(" ", "").replace("\u00a0", "")
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(",", "") if t.rfind(".") > t.rfind(",") else t.replace(".", "").replace(",", ".")
    elif "," in t:
        t = t.replace(",", ".")
    n = float(t)
    if not math.isfinite(n):
        raise ValueError
    return n


def tipo_excel(texto: str) -> str | None:
    t = normalizar(texto)
    if t in ("", "insumo", "insumos", "materia prima", "mp", "envase", "envases"):
        return "insumo"
    if t in ("producto terminado", "productos terminados", "terminado", "producto", "pt"):
        return "terminado"
    return None


def cantidad_texto(n: float) -> str:
    return f"{n:,.2f}".rstrip("0").rstrip(".") if n % 1 else f"{n:,.0f}"


def analizar_importacion(db: Session, filas: list[list[str]]) -> dict:
    """Revisa cada fila y dice qué se haría con ella, sin guardar nada."""
    mapa = {}
    for inicio, fila in enumerate(filas[:15]):
        mapa = {}
        for c, titulo in enumerate(fila):
            clave = ALIAS_COLUMNA.get(normalizar(titulo))
            if clave and clave not in mapa:
                mapa[clave] = c
        if "codigo" in mapa and "nombre" in mapa:
            break
    else:
        raise HTTPException(400, "No se encontraron las columnas «Código» y «Nombre». Descarga la plantilla y usa sus títulos.")
    datos = filas[inicio + 1:]
    if len(datos) > MAX_FILAS_IMPORTAR:
        raise HTTPException(400, f"El archivo tiene más de {MAX_FILAS_IMPORTAR} filas. Divídelo en partes.")

    productos = {p.codigo: p for p in db.scalars(select(Producto))}
    proveedores = {normalizar(p.nombre): p for p in db.scalars(select(Proveedor))}
    nombre_proveedor = {p.id: p.nombre for p in proveedores.values()}
    almacenes = {normalizar(a.nombre): a for a in almacenes_activos(db)}
    stock_de = dict(db.execute(select(Movimiento.producto_id, func.sum(Movimiento.cantidad))
                               .where(VIGENTE).group_by(Movimiento.producto_id)).all())
    vistos: dict[str, int] = {}
    proveedores_nuevos: dict[str, str] = {}
    resultado = []

    for n, fila in enumerate(datos, start=inicio + 2):
        if not any(str(x).strip() for x in fila):
            continue
        celda = lambda k: str(fila[mapa[k]]).strip() if k in mapa and mapa[k] < len(fila) else ""
        errores, cambios, notas, valores = [], [], [], {}
        codigo, nombre = celda("codigo").upper(), celda("nombre")
        if not codigo:
            errores.append("falta el código")
        elif len(codigo) > 50:
            errores.append("el código tiene más de 50 caracteres")
        elif codigo in vistos:
            errores.append(f"el código está repetido (también en la fila {vistos[codigo]})")
        else:
            vistos[codigo] = n
        if len(nombre) > 200:
            errores.append("el nombre tiene más de 200 caracteres")
        elif nombre:
            valores["nombre"] = nombre
        if celda("tipo"):
            tipo = tipo_excel(celda("tipo"))
            if tipo:
                valores["tipo"] = tipo
            else:
                errores.append(f"tipo «{celda('tipo')}» no válido: usa Insumo o Producto terminado")
        if celda("unidad"):
            if len(celda("unidad")) > 20:
                errores.append("la unidad tiene más de 20 caracteres")
            else:
                valores["unidad"] = celda("unidad")
        for clave, etiqueta, maximo in (("minimo", "stock mínimo", MAX_CANTIDAD), ("stock", "stock actual", MAX_CANTIDAD),
                                         ("costo", "costo", MAX_PRECIO), ("precio", "precio", MAX_PRECIO)):
            try:
                valor = numero_excel(celda(clave))
            except ValueError:
                errores.append(f"el {etiqueta} «{celda(clave)}» no es un número")
                continue
            if valor is None:
                continue
            if valor < 0:
                errores.append(f"el {etiqueta} no puede ser negativo")
            elif valor > maximo:
                errores.append(f"el {etiqueta} es demasiado grande")
            else:
                valores[clave] = numeros.costo(valor)
        if celda("proveedor"):
            texto = celda("proveedor")
            existente = proveedores.get(normalizar(texto))
            if len(texto) > 120:
                errores.append("el nombre del proveedor tiene más de 120 caracteres")
            elif existente and not existente.activo:
                errores.append(f"el proveedor {existente.nombre} está desactivado")
            else:
                valores["proveedor"] = existente.nombre if existente else texto
                if not existente:
                    proveedores_nuevos.setdefault(normalizar(texto), texto)

        if celda("almacen"):
            alm = almacenes.get(normalizar(celda("almacen")))
            if alm:
                valores["almacen_id"] = alm.id
            else:
                errores.append(f"el almacén «{celda('almacen')}» no existe: créalo en Ajustes › Almacenes")
        p = productos.get(codigo)
        if p is None:
            accion = "nuevo"
            if not nombre:
                errores.append("falta el nombre")
            if valores.get("stock"):
                notas.append(f"entra con {cantidad_texto(valores['stock'])} {valores.get('unidad', 'unidad')} de inventario inicial")
        else:
            accion = "actualizar"
            comparar = [
                ("nombre", "nombre", p.nombre, lambda v: v),
                ("tipo", "tipo", p.tipo, lambda v: NOMBRE_TIPO[v]),
                ("unidad", "unidad", p.unidad, lambda v: v),
                ("minimo", "stock mínimo", p.stock_minimo, cantidad_texto),
                ("costo", "costo", p.costo, lambda v: f"S/ {v:,.2f}"),
                ("precio", "precio", p.precio, lambda v: f"S/ {v:,.2f}"),
                ("proveedor", "proveedor", nombre_proveedor.get(p.proveedor_id, ""), lambda v: v or "ninguno"),
            ]
            for clave, etiqueta, actual, mostrar in comparar:
                if clave in valores and valores[clave] != actual:
                    cambios.append(f"{etiqueta}: {mostrar(actual) if actual not in (None, '') else 'vacío'} → {mostrar(valores[clave])}")
            if not p.activo:
                cambios.append("estaba desactivado: se vuelve a activar")
            actual = stock_de.get(p.id, 0) or 0
            if "stock" in valores and abs(valores["stock"] - actual) > 1e-9:
                notas.append(f"el stock no se cambia (hoy hay {cantidad_texto(actual)}); para corregirlo usa Conteo físico")
            if not cambios:
                accion = "igual"
        if errores:
            accion = "error"
        resultado.append({"fila": n, "codigo": codigo, "nombre": nombre or (p.nombre if p else ""),
                          "accion": accion, "errores": errores, "cambios": cambios, "notas": notas, "valores": valores})

    cuenta = {a: sum(1 for r in resultado if r["accion"] == a) for a in ("nuevo", "actualizar", "igual", "error")}
    return {"filas": resultado, "cuenta": cuenta, "columnas": sorted(mapa, key=mapa.get),
            "proveedores_nuevos": sorted(proveedores_nuevos.values(), key=str.lower)}


def aplicar_importacion(db: Session, analisis: dict, usuario: Usuario) -> None:
    proveedores = {normalizar(p.nombre): p for p in db.scalars(select(Proveedor))}
    for nombre in analisis["proveedores_nuevos"]:
        proveedor = Proveedor(nombre=nombre)
        db.add(proveedor)
        proveedores[normalizar(nombre)] = proveedor
    db.flush()
    productos = {p.codigo: p for p in db.scalars(select(Producto))}
    for fila in analisis["filas"]:
        v = fila["valores"]
        proveedor_id = proveedores[normalizar(v["proveedor"])].id if "proveedor" in v else None
        if fila["accion"] == "nuevo":
            p = Producto(codigo=fila["codigo"], nombre=v["nombre"], tipo=v.get("tipo", "insumo"),
                         unidad=v.get("unidad", "unidad"), stock_minimo=v.get("minimo", 0),
                         costo=v.get("costo", 0), precio=v.get("precio", 0), proveedor_id=proveedor_id)
            db.add(p)
            db.flush()
            if v.get("stock"):
                db.add(Movimiento(producto_id=p.id, cantidad=v["stock"], motivo=MOTIVO_INICIAL,
                                  usuario=usuario.nombre, usuario_id=usuario.id,
                                  costo_unitario=v.get("costo") or None,
                                  almacen_id=v.get("almacen_id") or almacen_principal(db).id))
        elif fila["accion"] == "actualizar":
            p = productos[fila["codigo"]]
            for clave, campo in (("nombre", "nombre"), ("tipo", "tipo"), ("unidad", "unidad"),
                                 ("minimo", "stock_minimo"), ("costo", "costo"), ("precio", "precio")):
                if clave in v:
                    setattr(p, campo, v[clave])
            if proveedor_id is not None:
                p.proveedor_id = proveedor_id
            p.activo = True


class ArchivoImportar(BaseModel):
    nombre: str = Field(max_length=200)                 # nombre del archivo: dice si es .xlsx o .csv
    archivo: str = Field(max_length=7_000_000)          # contenido en base64
    confirmar: bool = False                             # False = solo revisar; True = guardar


@app.post("/productos/importar")
async def importar_productos(datos: ArchivoImportar, db: Session = Depends(get_db),
                             usuario: Usuario = Depends(solo_admin)):
    texto = datos.archivo.split(",", 1)[1] if datos.archivo[:100].count(",") else datos.archivo
    try:
        contenido = base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "No se pudo leer el archivo")
    if len(contenido) > MAX_ARCHIVO:
        raise HTTPException(400, "El archivo pesa más de 5 MB")
    try:
        filas = excel.leer_tabla(contenido, datos.nombre, "Productos")
    except excel.ArchivoInvalido as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "No se pudo leer el archivo. Ábrelo en Excel, guárdalo como .xlsx y vuelve a intentarlo.")
    if datos.confirmar:
        bloquear_escritura(db)   # nadie más cambia productos mientras se importa
    analisis = analizar_importacion(db, filas)
    cuenta = analisis["cuenta"]
    if datos.confirmar:
        if cuenta["error"]:
            raise HTTPException(400, f"Hay {cuenta['error']} {'fila' if cuenta['error'] == 1 else 'filas'} con errores. "
                                     "Corrígelas en el Excel y vuelve a subirlo.")
        if not cuenta["nuevo"] and not cuenta["actualizar"]:
            raise HTTPException(400, "No hay nada que importar: todo está igual que en la app.")
        aplicar_importacion(db, analisis, usuario)
        registrar(db, usuario, "producto", f"Importó desde {datos.nombre[:80]}: {cuenta['nuevo']} productos nuevos y "
                                           f"{cuenta['actualizar']} actualizados" +
                  (f"; proveedores nuevos: {', '.join(analisis['proveedores_nuevos'])}" if analisis["proveedores_nuevos"] else ""))
        db.commit()
        await gestor.avisar({"evento": "productos_importados"})
    for fila in analisis["filas"]:
        del fila["valores"]
    return {**analisis, "guardado": datos.confirmar}


def hojas_excel(filas_productos: list[list]) -> list[dict]:
    return [
        {"nombre": "Productos", "encabezado": True, "texto": [0],
         "anchos": [a for _, _, a in COLUMNAS_EXCEL], "listas": {2: list(NOMBRE_TIPO.values())},
         "filas": [[t for _, t, _ in COLUMNAS_EXCEL], *filas_productos]},
        {"nombre": "Instrucciones", "titulo": True, "anchos": [110], "filas": [[t] for t in INSTRUCCIONES_EXCEL]},
    ]


def respuesta_excel(contenido: bytes, nombre: str) -> Response:
    return Response(contenido, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store"})


@app.get("/productos/plantilla")
def plantilla_productos(_: Usuario = Depends(solo_admin)):
    return respuesta_excel(excel.escribir_xlsx(hojas_excel([])), "plantilla-productos.xlsx")


@app.get("/productos/excel")
def exportar_productos(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """Los productos activos en el mismo formato de la plantilla: se pueden corregir y volver a subir."""
    proveedores = {p.id: p.nombre for p in db.scalars(select(Proveedor))}
    consulta, _, _ = consulta_stock()
    filas = [[p.codigo, p.nombre, NOMBRE_TIPO.get(p.tipo, p.tipo), p.unidad, p.stock_minimo, stock,
              p.costo, p.precio, proveedores.get(p.proveedor_id, "")]
             for p, stock, _, _ in db.execute(consulta.where(Producto.activo).order_by(Producto.codigo)).all()]
    return respuesta_excel(excel.escribir_xlsx(hojas_excel(filas)), f"productos-{date.today():%Y-%m-%d}.xlsx")


@app.post("/productos/{producto_id}/activo")
async def cambiar_activo(
    producto_id: int, datos: EstadoActivo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not datos.activo:
        stock = calcular_stock(db, producto_id)
        if stock > 0:
            raise HTTPException(400, f"Todavía hay {stock:g} {producto.unidad} de {producto.nombre}. "
                                     "Registra la salida (o una merma) hasta dejarlo en 0 antes de desactivarlo.")
    if producto.activo != datos.activo:
        registrar(db, admin, "producto", f"{'Reactivó' if datos.activo else 'Desactivó'} {producto.codigo} {producto.nombre}")
    producto.activo = datos.activo
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto.id})
    return {"id": producto.id, "activo": producto.activo}


@app.get("/productos")
def listar_productos(db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual)):
    consulta, _stock, _estado = consulta_stock()
    con_receta = set(db.scalars(select(RecetaInsumo.producto_id).distinct()).all())
    presentaciones = presentaciones_por_producto(db)
    vencimientos = proximos_vencimientos(db)
    por_almacen = stock_por_almacen(db)
    return [
        {
            **(montos(p, stock) if es_admin(usuario) else {}),
            "id": p.id,
            "codigo": p.codigo,
            "nombre": p.nombre,
            "tipo": p.tipo,
            "unidad": p.unidad,
            "stock": stock,
            "stock_minimo": p.stock_minimo,
            "estado": estado,
            "activo": p.activo,
            "proveedor_id": p.proveedor_id,
            "tiene_receta": p.id in con_receta,
            "presentaciones": presentaciones.get(p.id, []),
            "usa_lotes": p.usa_lotes,
            "vida_util_dias": p.vida_util_dias,
            "fiscalizado": p.fiscalizado,
            "vencimiento": vencimientos.get(p.id) if p.usa_lotes else None,
            "stock_almacenes": {str(a): st for a, st in por_almacen.get(p.id, {}).items()},
        }
        for p, stock, _ultimo, estado in db.execute(consulta.order_by(Producto.codigo)).all()
    ]


# ---------- Registro de cambios: consulta (solo administrador) ----------
TIPOS_REGISTRO = {"producto": "Productos", "anulacion": "Anulaciones", "conteo": "Conteos", "usuario": "Usuarios",
                  "proveedor": "Proveedores", "empresa": "Empresa", "ajustes": "Ajustes", "copias": "Copias", "actualizacion": "Actualizaciones"}


@app.get("/registro")
def ver_registro(desde: date | None = None, hasta: date | None = None, tipo: str = "", limite: int = 500,
                 db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    consulta = select(Registro).order_by(Registro.fecha.desc(), Registro.id.desc())
    if desde:
        consulta = consulta.where(Registro.fecha >= datetime.combine(desde, time.min))
    if hasta:
        consulta = consulta.where(Registro.fecha < datetime.combine(hasta + timedelta(days=1), time.min))
    if tipo:
        consulta = consulta.where(Registro.tipo == tipo)
    limite = max(1, min(limite, 2000))
    filas = db.scalars(consulta.limit(limite + 1)).all()
    return {"truncado": len(filas) > limite, "tipos": TIPOS_REGISTRO, "registro": [
        {"id": r.id, "fecha": r.fecha.strftime("%d/%m/%Y %H:%M"), "usuario": r.usuario, "tipo": r.tipo,
         "tipo_nombre": TIPOS_REGISTRO.get(r.tipo, r.tipo), "descripcion": r.descripcion}
        for r in filas[:limite]]}


@app.get("/registro-cambios")
def pagina_registro(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("registro.html")


# ---------- Almacenes: lista, crear, renombrar, desactivar ----------
class AlmacenDatos(BaseModel):
    nombre: str = Field(max_length=60)


def datos_almacen(db: Session, a: Almacen, principal_id: int) -> dict:
    con_stock = db.scalar(select(func.count()).select_from(
        select(Movimiento.producto_id).where(Movimiento.almacen_id == a.id, VIGENTE)
        .group_by(Movimiento.producto_id).having(func.sum(Movimiento.cantidad) > 1e-9).subquery()))
    return {"id": a.id, "nombre": a.nombre, "activo": a.activo, "principal": a.id == principal_id,
            "reproceso": a.reproceso, "productos_con_stock": con_stock or 0}


NOMBRE_REPROCESO = "Reproceso"


def almacen_reproceso(db: Session, crear: bool = True) -> Almacen | None:
    """El almacén donde esperan las unidades devueltas con fallas. Se crea con la primera devolución
    con fallas (así, quien no lo usa no ve un almacén de más)."""
    a = db.scalar(select(Almacen).where(Almacen.reproceso).order_by(Almacen.id))
    if a or not crear:
        if a and not a.activo and crear:
            a.activo = True
        return a
    almacen_principal(db)   # el principal tiene que existir antes, para que no sea este
    nombre = NOMBRE_REPROCESO
    n = 2
    while db.scalar(select(Almacen).where(func.lower(Almacen.nombre) == nombre.lower())):
        nombre = f"{NOMBRE_REPROCESO} {n}"
        n += 1
    a = Almacen(nombre=nombre, reproceso=True)
    db.add(a)
    db.flush()
    return a


@app.get("/almacenes")
def listar_almacenes(db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    principal = almacen_principal(db)
    db.commit()
    return [datos_almacen(db, a, principal.id) for a in db.scalars(select(Almacen).order_by(Almacen.id))]


def nombre_almacen_libre(db: Session, nombre: str, excepto: int | None = None) -> str:
    nombre = " ".join(nombre.split())
    if len(nombre) < 2:
        raise HTTPException(400, "Escribe el nombre del almacén")
    for a in db.scalars(select(Almacen)):
        if a.id != excepto and normalizar(a.nombre) == normalizar(nombre):
            raise HTTPException(400, f"Ya existe el almacén {a.nombre}")
    return nombre


@app.post("/almacenes")
def crear_almacen(datos: AlmacenDatos, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    principal = almacen_principal(db)
    a = Almacen(nombre=nombre_almacen_libre(db, datos.nombre))
    db.add(a)
    registrar(db, admin, "ajustes", f"Creó el almacén {a.nombre}")
    db.commit()
    return datos_almacen(db, a, principal.id)


@app.put("/almacenes/{almacen_id}")
def renombrar_almacen(almacen_id: int, datos: AlmacenDatos, db: Session = Depends(get_db),
                      admin: Usuario = Depends(solo_admin)):
    a = db.get(Almacen, almacen_id)
    if not a:
        raise HTTPException(404, "Almacén no encontrado")
    nuevo = nombre_almacen_libre(db, datos.nombre, excepto=almacen_id)
    if nuevo != a.nombre:
        registrar(db, admin, "ajustes", f"Renombró el almacén {a.nombre} → {nuevo}")
        a.nombre = nuevo
    db.commit()
    return datos_almacen(db, a, almacen_principal(db).id)


@app.post("/almacenes/{almacen_id}/activo")
def activar_almacen(almacen_id: int, datos: EstadoActivo, db: Session = Depends(get_db),
                    admin: Usuario = Depends(solo_admin)):
    bloquear_escritura(db)
    a = db.get(Almacen, almacen_id)
    if not a:
        raise HTTPException(404, "Almacén no encontrado")
    if not datos.activo and a.activo:
        if not a.reproceso and len([x for x in almacenes_activos(db) if not x.reproceso]) <= 1:
            raise HTTPException(400, "Tiene que quedar al menos un almacén activo")
        con_stock = datos_almacen(db, a, 0)["productos_con_stock"]
        if con_stock:
            raise HTTPException(400, f"{a.nombre} todavía tiene stock de {con_stock} "
                                     f"{'producto' if con_stock == 1 else 'productos'}: trasládalo a otro almacén primero")
    if a.activo != datos.activo:
        registrar(db, admin, "ajustes", f"{'Reactivó' if datos.activo else 'Desactivó'} el almacén {a.nombre}")
    a.activo = datos.activo
    db.commit()
    return datos_almacen(db, a, almacen_principal(db).id)


# ---------- Traslados entre almacenes ----------
class Traslado(BaseModel):
    cantidad: float = Field(gt=0, allow_inf_nan=False, le=MAX_CANTIDAD)
    desde_id: int
    hacia_id: int
    lote_id: int | None = None   # productos con lotes: de qué lote (0 = el stock sin lote)


@app.post("/productos/{producto_id}/traslados")
async def trasladar(producto_id: int, datos: Traslado, db: Session = Depends(get_db),
                    usuario: Usuario = Depends(usuario_actual)):
    """Pasa stock de un almacén a otro: una salida en el origen y una entrada en el destino, unidas.
    Anular la salida deshace el traslado completo."""
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not producto.activo:
        raise HTTPException(400, f"{producto.nombre} está desactivado")
    desde, hacia = resolver_almacen(db, datos.desde_id), resolver_almacen(db, datos.hacia_id)
    if desde.id == hacia.id:
        raise HTTPException(400, "Elige dos almacenes distintos")
    lote = None
    if producto.usa_lotes:
        if datos.lote_id is None:
            raise HTTPException(400, f"{producto.nombre} lleva control de lotes: elige qué lote se traslada")
        if datos.lote_id:
            lote = db.get(Lote, datos.lote_id)
            if not lote or lote.producto_id != producto_id:
                raise HTTPException(400, "Ese lote no es de este producto. Recarga la página.")
        hay = stock_de_lote(db, producto_id, lote.id if lote else None, desde.id)
        que = f"del lote {lote.codigo}" if lote else "sin lote"
    else:
        hay = calcular_stock(db, producto_id, desde.id)
        que = ""
    if hay < datos.cantidad - 1e-9:
        raise HTTPException(400, f"En {desde.nombre} solo hay {hay:g} {producto.unidad} {que}".strip())
    salida = Movimiento(producto_id=producto_id, cantidad=-datos.cantidad, motivo=f"traslado a {hacia.nombre}"[:100],
                        usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=producto.costo,
                        lote_id=lote.id if lote else None, almacen_id=desde.id)
    db.add(salida)
    db.flush()
    db.add(Movimiento(producto_id=producto_id, cantidad=datos.cantidad, motivo=f"traslado desde {desde.nombre}"[:100],
                      usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=producto.costo,
                      lote_id=lote.id if lote else None, almacen_id=hacia.id, origen_id=salida.id))
    db.commit()
    await gestor.avisar({"evento": "stock_cambiado", "producto_id": producto_id, "stock": calcular_stock(db, producto_id)})
    return {"producto": producto.nombre, "cantidad": datos.cantidad, "unidad": producto.unidad,
            "desde": desde.nombre, "hacia": hacia.nombre, "lote": lote.codigo if lote else None,
            "en_desde": calcular_stock(db, producto_id, desde.id), "en_hacia": calcular_stock(db, producto_id, hacia.id)}


# ---------- Lotes y vencimientos ----------
DIAS_POR_VENCER = 30


def stock_por_lote(db: Session, producto_id: int, almacen_id: int | None = None) -> dict[int | None, float]:
    """Stock de cada lote del producto (en total o en un almacén). None = sin lote."""
    consulta = (select(Movimiento.lote_id, func.sum(Movimiento.cantidad))
                .where(Movimiento.producto_id == producto_id, VIGENTE).group_by(Movimiento.lote_id))
    if almacen_id is not None:
        consulta = consulta.where(Movimiento.almacen_id == almacen_id)
    return dict(db.execute(consulta).all())


def stock_de_lote(db: Session, producto_id: int, lote_id: int | None, almacen_id: int | None = None) -> float:
    return stock_por_lote(db, producto_id, almacen_id).get(lote_id, 0) or 0


def lotes_con_stock(db: Session, producto: Producto, almacen_id: int | None = None) -> list[dict]:
    """Lotes con stock, en el orden en que conviene sacarlos: primero lo que no tiene lote
    (es lo más antiguo), luego lo que vence antes, y al final lo que no tiene vencimiento."""
    stocks = stock_por_lote(db, producto.id, almacen_id)
    hoy = date.today()
    lotes = []
    if (stocks.get(None) or 0) > 1e-9:
        lotes.append({"id": 0, "codigo": "Sin lote", "vencimiento": None, "dias": None,
                      "stock": round(stocks[None], 6), "orden": (0, date.min, datetime.min)})
    for l in db.scalars(select(Lote).where(Lote.producto_id == producto.id)):
        s = stocks.get(l.id) or 0
        if s > 1e-9:
            lotes.append({"id": l.id, "codigo": l.codigo, "vencimiento": l.vencimiento.isoformat() if l.vencimiento else None,
                          "dias": (l.vencimiento - hoy).days if l.vencimiento else None, "stock": round(s, 6),
                          "orden": (1, l.vencimiento or date.max, l.creado)})
    lotes.sort(key=lambda l: l["orden"])
    for l in lotes:
        del l["orden"]
    return lotes


def repartir_por_lotes(db: Session, producto: Producto, cantidad: float,
                       almacen_id: int | None = None) -> list[tuple[int | None, float]]:
    """Qué sacar de cada lote (de un almacén) para completar la cantidad, empezando por lo que vence antes."""
    partes, falta = [], cantidad
    for l in lotes_con_stock(db, producto, almacen_id):
        if falta <= 1e-9:
            break
        parte = round(min(falta, l["stock"]), 6)
        partes.append((l["id"] or None, parte))
        falta = round(falta - parte, 6)
    if falta > 1e-9:   # el stock total alcanzaba, pero no el de los lotes (no debería pasar)
        partes.append((None, falta))
    return partes


def sugerir_lote(db: Session, producto: Producto) -> str:
    """Código para un lote nuevo: L + fecha (L261112); si ya existe, L261112-2, -3…"""
    base = "L" + date.today().strftime("%y%m%d")
    usados = set(db.scalars(select(Lote.codigo).where(Lote.producto_id == producto.id, Lote.codigo.like(base + "%"))))
    if base not in usados:
        return base
    n = 2
    while f"{base}-{n}" in usados:
        n += 1
    return f"{base}-{n}"


def lote_del_movimiento(db: Session, producto: Producto, datos: "MovimientoNuevo", motivo: str,
                        almacen: Almacen | None = None) -> Lote | None:
    """Entradas: crea el lote o suma al existente. Salidas: revisa que el lote elegido alcance."""
    if datos.cantidad > 0:
        codigo = (datos.lote or "").strip().upper()
        if not codigo:
            raise HTTPException(400, f"{producto.nombre} lleva control de lotes: indica el lote de esta entrada")
        lote = db.scalar(select(Lote).where(Lote.producto_id == producto.id, Lote.codigo == codigo))
        if lote:
            if datos.vencimiento and lote.vencimiento and datos.vencimiento != lote.vencimiento:
                raise HTTPException(400, f"El lote {codigo} ya existe y vence el {lote.vencimiento:%d/%m/%Y}. "
                                         "Si es otro lote, usa otro código.")
            if datos.vencimiento and not lote.vencimiento:
                lote.vencimiento = datos.vencimiento
            return lote
        vencimiento = datos.vencimiento
        if vencimiento is None and producto.vida_util_dias and motivo == MOTIVO_PRODUCCION:
            vencimiento = date.today() + timedelta(days=producto.vida_util_dias)
        lote = Lote(producto_id=producto.id, codigo=codigo, vencimiento=vencimiento)
        db.add(lote)
        db.flush()
        return lote
    # Salida
    if datos.lote_id is None:
        raise HTTPException(400, f"{producto.nombre} lleva control de lotes: elige de qué lote sale")
    lote = None
    if datos.lote_id:
        lote = db.get(Lote, datos.lote_id)
        if not lote or lote.producto_id != producto.id:
            raise HTTPException(400, "Ese lote no es de este producto. Recarga la página.")
    hay = stock_de_lote(db, producto.id, lote.id if lote else None, almacen.id if almacen else None)
    if hay + datos.cantidad < -1e-9:
        nombre = f"El lote {lote.codigo}" if lote else "El stock sin lote"
        donde = f" en {almacen.nombre}" if almacen and len(almacenes_activos(db)) > 1 else ""
        raise HTTPException(400, f"{nombre} solo tiene {hay:g} {producto.unidad}{donde}. "
                                 "Registra el resto como otra salida, desde otro lote.")
    return lote


def proximos_vencimientos(db: Session) -> dict[int, str]:
    """Para cada producto, el vencimiento más cercano entre sus lotes con stock."""
    stock = func.sum(Movimiento.cantidad)
    filas = db.execute(
        select(Lote.producto_id, func.min(Lote.vencimiento))
        .where(Lote.vencimiento.is_not(None), Lote.id.in_(
            select(Movimiento.lote_id).where(VIGENTE, Movimiento.lote_id.is_not(None))
            .group_by(Movimiento.lote_id).having(stock > 1e-9)))
        .group_by(Lote.producto_id)).all()
    return {pid: v.isoformat() for pid, v in filas if v}


@app.get("/productos/{producto_id}/lotes")
def ver_lotes(producto_id: int, almacen_id: int | None = None, db: Session = Depends(get_db),
              _: Usuario = Depends(usuario_actual)):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    sugerido = sugerir_lote(db, producto)
    vence = (date.today() + timedelta(days=producto.vida_util_dias)).isoformat() if producto.vida_util_dias else None
    todos = [{"codigo": l.codigo, "vencimiento": l.vencimiento.isoformat() if l.vencimiento else None}
             for l in db.scalars(select(Lote).where(Lote.producto_id == producto_id).order_by(Lote.creado.desc()))]
    return {"con_stock": lotes_con_stock(db, producto, almacen_id), "todos": todos[:200],
            "sugerido": sugerido, "vencimiento_sugerido": vence}


@app.get("/lotes/vencimientos")
def lotes_por_vencer(dias: int = DIAS_POR_VENCER, db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Lotes con stock que ya vencieron o vencen en los próximos días."""
    dias = max(0, min(dias, 3650))
    limite = date.today() + timedelta(days=dias)
    resultado = []
    con_lotes = db.scalars(select(Producto).where(Producto.usa_lotes, Producto.activo)).all()
    for p in con_lotes:
        for l in lotes_con_stock(db, p):
            if l["vencimiento"] and date.fromisoformat(l["vencimiento"]) <= limite:
                resultado.append({**l, "producto_id": p.id, "producto": p.nombre, "codigo_producto": p.codigo,
                                  "unidad": p.unidad, "vencido": l["dias"] < 0})
    resultado.sort(key=lambda l: (l["dias"], l["producto"]))
    return {"dias": dias, "lotes": resultado, "productos_con_lotes": len(con_lotes)}


@app.get("/lotes/{lote_id}")
def trazabilidad_lote(lote_id: int, db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual)):
    """De dónde vino un lote y a dónde fue: compra o producción (con los lotes de insumos que usó),
    ventas, y en qué producciones se usó."""
    lote = db.get(Lote, lote_id)
    if not lote:
        raise HTTPException(404, "Lote no encontrado")
    producto = db.get(Producto, lote.producto_id)
    nombre_lote = lambda i: (db.get(Lote, i).codigo if i else "sin lote")

    def resumen(m: Movimiento) -> dict:
        proveedor = db.get(Proveedor, m.proveedor_id).nombre if m.proveedor_id else None
        return {"id": m.id, "fecha": m.fecha.strftime("%d/%m/%Y %H:%M"), "cantidad": m.cantidad,
                "motivo": m.motivo, "usuario": m.usuario, "proveedor": proveedor, "anulado": m.anulado,
                "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion}

    movimientos = []
    for m in db.scalars(select(Movimiento).where(Movimiento.lote_id == lote_id).order_by(Movimiento.fecha, Movimiento.id)):
        dato = resumen(m)
        if m.cantidad > 0 and m.tipo == "produccion":
            # Producción de este lote: qué insumos (y de qué lotes) llevó
            dato["insumos"] = [
                {"producto": i.nombre, "codigo": i.codigo, "unidad": i.unidad, "cantidad": -c.cantidad,
                 "lote": nombre_lote(c.lote_id), "lote_id": c.lote_id}
                for c, i in db.execute(select(Movimiento, Producto).join(Producto, Producto.id == Movimiento.producto_id)
                                       .where(Movimiento.origen_id == m.id).order_by(Producto.nombre))]
            reproc = db.execute(select(ReprocesoInsumo, Producto).join(Producto, Producto.id == ReprocesoInsumo.insumo_id)
                                .where(ReprocesoInsumo.produccion_id == m.id).order_by(Producto.nombre)).all()
            if reproc:
                dato["materia_reprocesada"] = [
                    {"producto": i.nombre, "unidad": i.unidad, "cantidad": r.cantidad, "fiscalizado": i.fiscalizado,
                     "estimado": r.estimado} for r, i in reproc]
        origen = db.get(Movimiento, m.origen_id) if m.origen_id else None
        if origen and origen.tipo == "produccion":
            # Se usó en una producción: qué se produjo y en qué lote
            hecho = db.get(Producto, origen.producto_id)
            dato["produccion"] = {"producto": hecho.nombre, "codigo": hecho.codigo, "unidad": hecho.unidad,
                                  "cantidad": origen.cantidad, "lote": nombre_lote(origen.lote_id),
                                  "lote_id": origen.lote_id, "fecha": origen.fecha.strftime("%d/%m/%Y")}
        movimientos.append(dato)
    stock = sum(m["cantidad"] for m in movimientos if not m["anulado"])
    hoy = date.today()
    return {
        "id": lote.id, "codigo": lote.codigo, "producto_id": producto.id, "producto": producto.nombre,
        "codigo_producto": producto.codigo, "unidad": producto.unidad, "stock": round(stock, 6),
        "vencimiento": lote.vencimiento.isoformat() if lote.vencimiento else None,
        "dias": (lote.vencimiento - hoy).days if lote.vencimiento else None,
        "creado": lote.creado.strftime("%d/%m/%Y"), "movimientos": movimientos,
    }


# ---------- Presentaciones: cilindros, bidones, cajas… ----------
MAX_PRESENTACIONES = 10


def presentaciones_por_producto(db: Session) -> dict[int, list[dict]]:
    resultado: dict[int, list[dict]] = {}
    for pr in db.scalars(select(Presentacion).order_by(Presentacion.factor)):
        resultado.setdefault(pr.producto_id, []).append({"id": pr.id, "nombre": pr.nombre, "factor": pr.factor})
    return resultado


def texto_presentacion(pr: Presentacion, producto: Producto) -> str:
    return f"{pr.nombre} ({pr.factor:g} {producto.unidad})"[:60]


class PresentacionDatos(BaseModel):
    id: int | None = None   # None = nueva
    nombre: str = Field(max_length=40)
    factor: float = Field(allow_inf_nan=False)


class ListaPresentaciones(BaseModel):
    presentaciones: list[PresentacionDatos] = Field(max_length=MAX_PRESENTACIONES)


@app.put("/productos/{producto_id}/presentaciones")
async def guardar_presentaciones(producto_id: int, datos: ListaPresentaciones, db: Session = Depends(get_db),
                                 admin: Usuario = Depends(solo_admin)):
    """Reemplaza las presentaciones del producto. Los movimientos ya registrados no cambian."""
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    actuales = {pr.id: pr for pr in db.scalars(select(Presentacion).where(Presentacion.producto_id == producto_id))}
    vistos = set()
    for d in datos.presentaciones:
        nombre = d.nombre.strip()
        if not nombre:
            raise HTTPException(400, "Cada presentación necesita un nombre (por ejemplo: Cilindro, Caja, Bidón)")
        if nombre.lower() in vistos:
            raise HTTPException(400, f"La presentación «{nombre}» está repetida")
        if nombre.lower() == producto.unidad.strip().lower():
            raise HTTPException(400, f"«{nombre}» ya es la unidad del producto: no hace falta agregarla")
        if not 0 < d.factor <= MAX_CANTIDAD:
            raise HTTPException(400, f"Indica cuántos {producto.unidad} trae un(a) {nombre} (un número mayor que cero)")
        if d.id is not None and d.id not in actuales:
            raise HTTPException(400, "Una de las presentaciones ya no existe. Recarga la página.")
        vistos.add(nombre.lower())
    conservar = {d.id for d in datos.presentaciones if d.id is not None}
    for pr_id, pr in actuales.items():
        if pr_id not in conservar:
            db.delete(pr)
    for d in datos.presentaciones:
        pr = actuales[d.id] if d.id is not None else Presentacion(producto_id=producto_id)
        pr.nombre, pr.factor = d.nombre.strip(), round(d.factor, 6)
        db.add(pr)
    lista = ", ".join(f"{d.nombre.strip()} = {d.factor:g} {producto.unidad}" for d in datos.presentaciones) or "ninguna"
    registrar(db, admin, "producto", f"Cambió las presentaciones de {producto.codigo} {producto.nombre}: {lista}")
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto_id})
    return presentaciones_por_producto(db).get(producto_id, [])


@app.post("/productos/{producto_id}/movimientos")
async def registrar_movimiento(
    producto_id: int, datos: MovimientoNuevo, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    motivo = datos.motivo.strip()
    if not motivo:
        raise HTTPException(400, "Indica el motivo del movimiento")
    if datos.cantidad == 0:
        raise HTTPException(400, "La cantidad no puede ser cero")
    # Desde aquí hasta el commit, nadie más puede cambiar stock
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not producto.activo:
        raise HTTPException(400, f"{producto.nombre} está desactivado. Reactívalo para registrar movimientos.")
    if motivo == MOTIVO_STOCK_INICIAL:
        # Lo que ya había al empezar a usar la app: una sola vez, antes de cualquier otro movimiento.
        # Después, las diferencias se corrigen con el conteo físico.
        if datos.cantidad < 0:
            raise HTTPException(400, "El stock inicial es una entrada")
        ya = db.scalar(select(Movimiento.id).where(Movimiento.producto_id == producto_id, Movimiento.anulado.is_(False)).limit(1))
        if ya is not None:
            raise HTTPException(400, f"{producto.nombre} ya tiene movimientos: el stock inicial solo se carga al empezar. "
                                     "Para corregir lo que hay, usa el conteo físico.")
    if motivo == "compra" and producto.tipo == "terminado" and datos.cantidad > 0:
        # Lo que la empresa fabrica no se compra: entra con su producción (la pantalla ni lo ofrece)
        raise HTTPException(400, f"{producto.nombre} es un producto terminado: no se compra, se registra con su producción.")
    fecha_mov = fecha_del_movimiento(datos.fecha)
    documento = " ".join((datos.documento or "").split())[:60]
    cliente = " ".join((datos.cliente or "").split())[:120]

    presentacion = None
    if datos.presentacion_id is not None:
        presentacion = db.get(Presentacion, datos.presentacion_id)
        if not presentacion or presentacion.producto_id != producto_id:
            raise HTTPException(400, "Esa presentación no es de este producto. Recarga la página.")
        cantidad_presentacion = datos.cantidad
        datos.cantidad = round(datos.cantidad * presentacion.factor, 6)
        for campo in ("defectuosas", "reproceso", "base_receta"):
            if getattr(datos, campo) is not None:
                setattr(datos, campo, round(getattr(datos, campo) * presentacion.factor, 6))
        if abs(datos.cantidad) > MAX_CANTIDAD:
            raise HTTPException(400, "La cantidad es demasiado grande")
        if datos.costo_unitario is not None:
            datos.costo_unitario = round(datos.costo_unitario / presentacion.factor, 6)
        if datos.precio_unitario is not None:
            datos.precio_unitario = round(datos.precio_unitario / presentacion.factor, 6)

    almacen = resolver_almacen(db, datos.almacen_id)
    # Merma («merma: vencido»…); «ajuste» era su nombre anterior
    if almacen.reproceso and tipos.tipo_de_motivo(motivo) not in ("merma", "ajuste"):
        raise HTTPException(400, f"{almacen.nombre} solo guarda lo devuelto con fallas: úsalo en una producción "
                                 "(reproceso) o trasládalo a otro almacén.")
    defectuosas = round(datos.defectuosas or 0, 6) if motivo == MOTIVO_DEVOLUCION and datos.cantidad > 0 else 0
    if defectuosas and defectuosas > datos.cantidad + 1e-9:
        raise HTTPException(400, "Las unidades con fallas no pueden ser más que las devueltas")
    if motivo == MOTIVO_DEVOLUCION and datos.cantidad > 0 and producto.usa_lotes:
        codigo = (datos.lote or "").strip().upper()
        if codigo and not db.scalar(select(Lote).where(Lote.producto_id == producto.id, Lote.codigo == codigo)):
            raise HTTPException(400, f"El lote {codigo} no existe: lo devuelto vuelve al lote de donde salió")
    reproceso = None
    if motivo == MOTIVO_PRODUCCION and datos.cantidad > 0 and (datos.reproceso or 0) > 1e-9:
        reproceso = preparar_reproceso(db, producto, datos)
    varios = len(almacenes_activos(db)) > 1
    stock_actual = calcular_stock(db, producto_id)
    if stock_actual + datos.cantidad < -1e-9:
        raise HTTPException(400, f"Stock insuficiente: hay {stock_actual:g} {producto.unidad} de {producto.nombre}")
    if datos.cantidad < 0:
        en_almacen = calcular_stock(db, producto_id, almacen.id)
        if en_almacen + datos.cantidad < -1e-9:
            raise HTTPException(400, f"Stock insuficiente en {almacen.nombre}: hay {en_almacen:g} {producto.unidad} de "
                                     f"{producto.nombre}. Si está en otro almacén, trasládalo primero.")
    lote = lote_del_movimiento(db, producto, datos, motivo, almacen) if producto.usa_lotes else None

    proveedor_id = None
    if motivo == "compra" and datos.cantidad > 0:
        proveedor_id = (proveedor_valido(db, datos.proveedor_id) if "proveedor_id" in datos.model_fields_set
                        else producto.proveedor_id)
    costo = producto.costo
    if datos.costo_unitario is not None and datos.cantidad > 0 and es_admin(usuario):
        costo = datos.costo_unitario
        if motivo in ("compra", MOTIVO_STOCK_INICIAL):
            producto.costo = costo   # el costo del producto pasa a ser el de la última compra (o el del stock inicial)

    # Producción con receta: se revisan todos los insumos antes de registrar nada
    consumos = []
    almacen_insumos = almacen
    # Con reproceso, la materia prima nueva es para lo producido menos lo reprocesado (o lo que se indique)
    base = datos.cantidad
    if reproceso:
        base = datos.base_receta if datos.base_receta is not None else max(datos.cantidad - reproceso["cantidad"], 0)
    if motivo == MOTIVO_PRODUCCION and datos.cantidad > 0 and datos.usar_receta and base > 1e-9:
        if datos.almacen_insumos_id is not None:
            almacen_insumos = resolver_almacen(db, datos.almacen_insumos_id)
        consumos = consumos_de_produccion(db, producto, base, almacen_insumos.id)
        faltan = [f"{i.nombre} (necesitas {c:g} {i.unidad}, hay {s:g})" for i, c, s in consumos if s < c - 1e-9]
        if faltan:
            raise HTTPException(400, "No alcanzan los insumos" + (f" en {almacen_insumos.nombre}" if varios else "") +
                                     ": " + "; ".join(faltan))
        # Con la receta exacta (no con los consumos redondeados): así no depende del tamaño de la producción
        lineas = db.scalars(select(RecetaInsumo).where(RecetaInsumo.producto_id == producto.id)).all()
        costo_receta = sum(l.cantidad * db.get(Producto, l.insumo_id).costo for l in lineas) / (producto.rinde or 1)
        if reproceso and costo_receta > 0:
            # Lo reprocesado entra con el costo que ya tenía: el costo es el promedio de las dos partes
            costo_receta = (costo_receta * base + producto.costo * reproceso["cantidad"]) / datos.cantidad
        if costo_receta > 0:
            costo = numeros.costo(costo_receta)
            producto.costo = costo   # el costo del producto terminado es el de su última producción

    # Devolución con fallas: las buenas entran al almacén elegido y las con fallas al de reproceso,
    # en dos movimientos unidos (anular la devolución deshace las dos partes)
    buenas = round(datos.cantidad - defectuosas, 6)
    alm_fallas = almacen_reproceso(db) if defectuosas > 1e-9 else None
    if defectuosas > 1e-9 and buenas <= 1e-9:
        almacen, buenas = alm_fallas, defectuosas   # todo vino con fallas: un solo movimiento
        defectuosas = 0
        alm_fallas = None
        varios = True
    proporcion = buenas / datos.cantidad if presentacion else 1
    # Precio de esta venta: el que anote el administrador (descuento, otro precio) o el del producto
    precio = None
    if motivo == "venta":
        precio = datos.precio_unitario if datos.precio_unitario is not None and es_admin(usuario) else producto.precio
    movimiento = Movimiento(
        producto_id=producto_id, cantidad=buenas,
        motivo=motivo, usuario=usuario.nombre, usuario_id=usuario.id,
        costo_unitario=costo, precio_unitario=precio,
        proveedor_id=proveedor_id, fecha=fecha_mov, documento=documento, cliente=cliente,
        presentacion=texto_presentacion(presentacion, producto) if presentacion else None,
        cantidad_presentacion=round(abs(cantidad_presentacion) * proporcion, 6) if presentacion else None,
        lote_id=lote.id if lote else None,
        almacen_id=almacen.id,
    )
    db.add(movimiento)
    db.flush()   # para tener el id de la producción
    if alm_fallas:
        db.add(Movimiento(
            producto_id=producto_id, cantidad=defectuosas, motivo=f"{MOTIVO_DEVOLUCION} con fallas (para reproceso)",
            usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=costo,
            fecha=fecha_mov, documento=documento, cliente=cliente,
            presentacion=movimiento.presentacion,
            cantidad_presentacion=round(abs(cantidad_presentacion) - movimiento.cantidad_presentacion, 6) if presentacion else None,
            lote_id=lote.id if lote else None, almacen_id=alm_fallas.id, origen_id=movimiento.id))
    if reproceso:
        registrar_reproceso(db, producto, movimiento, reproceso, usuario)
    totales_insumos = {i.id: calcular_stock(db, i.id) for i, _c, _s in consumos}
    for insumo, cantidad, _stock in consumos:
        # Insumos con lotes: se descuenta primero de lo que vence antes (puede tocar varios lotes)
        partes = (repartir_por_lotes(db, insumo, cantidad, almacen_insumos.id) if insumo.usa_lotes
                  else [(None, cantidad)])
        for lote_id, parte in partes:
            db.add(Movimiento(
                producto_id=insumo.id, cantidad=-parte,
                motivo=f"consumo en producción: {datos.cantidad:g} {producto.nombre}"[:100],
                usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=insumo.costo,
                origen_id=movimiento.id, lote_id=lote_id, almacen_id=almacen_insumos.id,
                fecha=fecha_mov, documento=documento,
            ))
    db.commit()

    nuevo_stock = calcular_stock(db, producto_id)
    await avisar_cambio_stock(producto, stock_actual, nuevo_stock)
    for insumo, cantidad, _stock in consumos:
        await avisar_cambio_stock(insumo, totales_insumos[insumo.id], totales_insumos[insumo.id] - cantidad)
    respuesta = {
        "producto": producto.nombre,
        "stock_anterior": stock_actual,
        "stock_actual": nuevo_stock,
        "lote": lote.codigo if lote else None,
        "almacen": almacen.nombre if varios else None,
        "consumos": [{"nombre": i.nombre, "cantidad": c, "unidad": i.unidad} for i, c, _s in consumos],
    }
    if alm_fallas:
        respuesta["con_fallas"] = {"cantidad": defectuosas, "almacen": alm_fallas.nombre}
    if reproceso:
        respuesta["reproceso"] = {
            "cantidad": reproceso["cantidad"], "almacen": reproceso["almacen"].nombre,
            "contenido": [{"nombre": i.nombre, "cantidad": round(c, 4), "unidad": i.unidad}
                          for i, c in reproceso["contenido"].items()]}
    return respuesta


# ---------- Reproceso: unidades con fallas que vuelven a una producción ----------
def contenido_por_unidad(db: Session, producto: Producto, lote_id: int | None) -> tuple[dict[int, float], bool]:
    """Materia prima que trae cada unidad de un lote: {insumo_id: cantidad}, y si es estimado.

    Sale de lo que de verdad consumieron las producciones de ese lote (más lo que ya traía lo que se
    reprocesó en ellas). Si no hay producción registrada del lote (sin lote, o lote anterior a la app),
    se estima con la receta actual."""
    if lote_id:
        producciones = db.scalars(select(Movimiento).where(
            Movimiento.producto_id == producto.id, Movimiento.lote_id == lote_id, VIGENTE,
            Movimiento.tipo == "produccion", Movimiento.cantidad > 0)).all()
        hecho = sum(m.cantidad for m in producciones)
        if hecho > 1e-9:
            total: dict[int, float] = {}
            ids = [m.id for m in producciones]
            for c in db.scalars(select(Movimiento).where(Movimiento.origen_id.in_(ids), VIGENTE,
                                                         Movimiento.producto_id != producto.id)):
                total[c.producto_id] = total.get(c.producto_id, 0) - c.cantidad
            for r in db.scalars(select(ReprocesoInsumo).where(ReprocesoInsumo.produccion_id.in_(ids))):
                total[r.insumo_id] = total.get(r.insumo_id, 0) + r.cantidad
            return {i: c / hecho for i, c in total.items() if abs(c) > 1e-12}, False
    lineas = db.scalars(select(RecetaInsumo).where(RecetaInsumo.producto_id == producto.id)).all()
    return {l.insumo_id: l.cantidad / (producto.rinde or 1) for l in lineas}, True


def preparar_reproceso(db: Session, producto: Producto, datos: MovimientoNuevo) -> dict:
    """Revisa que haya esas unidades en el almacén Reproceso y calcula qué materia prima traen."""
    alm = almacen_reproceso(db, crear=False)
    cantidad = round(datos.reproceso, 6)
    hay = calcular_stock(db, producto.id, alm.id) if alm and alm.activo else 0
    if not alm or hay + 1e-9 < cantidad:
        raise HTTPException(400, f"Para reprocesar {cantidad:g} {producto.unidad} tiene que haberlas en el almacén "
                                 f"Reproceso (hay {hay:g}). Regístralas primero como devolución con fallas.")
    if datos.base_receta is not None and datos.base_receta > datos.cantidad + 1e-9:
        raise HTTPException(400, "La materia prima nueva no puede ser para más de lo que se produjo")
    if producto.usa_lotes and datos.reproceso_lote_id is not None:
        lote = db.get(Lote, datos.reproceso_lote_id) if datos.reproceso_lote_id else None
        if datos.reproceso_lote_id and (not lote or lote.producto_id != producto.id):
            raise HTTPException(400, "Ese lote no es de este producto. Recarga la página.")
        en_lote = stock_de_lote(db, producto.id, lote.id if lote else None, alm.id)
        if en_lote + 1e-9 < cantidad:
            nombre = f"el lote {lote.codigo}" if lote else "sin lote"
            raise HTTPException(400, f"En Reproceso solo hay {en_lote:g} {producto.unidad} de {nombre}")
        partes = [(lote.id if lote else None, cantidad)]
    elif producto.usa_lotes:
        partes = repartir_por_lotes(db, producto, cantidad, alm.id)
    else:
        partes = [(None, cantidad)]
    contenido: dict[Producto, float] = {}
    estimado = False
    for lote_id, parte in partes:
        por_unidad, est = contenido_por_unidad(db, producto, lote_id)
        estimado |= est
        for insumo_id, c in por_unidad.items():
            insumo = db.get(Producto, insumo_id)
            contenido[insumo] = contenido.get(insumo, 0) + c * parte
    return {"cantidad": cantidad, "almacen": alm, "partes": partes, "contenido": contenido, "estimado": estimado,
            "costo": producto.costo}


def registrar_reproceso(db: Session, producto: Producto, produccion: Movimiento, reproceso: dict, usuario: Usuario):
    """Saca del almacén Reproceso las unidades usadas y guarda la materia prima que traían."""
    for lote_id, parte in reproceso["partes"]:
        db.add(Movimiento(
            producto_id=producto.id, cantidad=-parte,
            motivo=f"reprocesado en producción: {produccion.cantidad:g} {producto.nombre}"[:100],
            usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=reproceso["costo"],
            origen_id=produccion.id, lote_id=lote_id, almacen_id=reproceso["almacen"].id, fecha=produccion.fecha))
    for insumo, c in reproceso["contenido"].items():
        db.add(ReprocesoInsumo(produccion_id=produccion.id, insumo_id=insumo.id, cantidad=round(c, 6),
                               estimado=reproceso["estimado"]))


@app.get("/productos/{producto_id}/reproceso")
def ver_reproceso(producto_id: int, cantidad: float = 0, lote_id: int | None = None,
                  db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Para el formulario de producción: cuánto hay para reprocesar (por lote) y qué materia prima trae."""
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    alm = almacen_reproceso(db, crear=False)
    if not alm or not alm.activo:
        return {"almacen": None, "stock": 0, "lotes": [], "contenido": [], "estimado": False}
    lotes = lotes_con_stock(db, producto, alm.id) if producto.usa_lotes else []
    cantidad = max(0.0, min(cantidad, MAX_CANTIDAD))
    if producto.usa_lotes and lote_id is None:
        partes = repartir_por_lotes(db, producto, cantidad, alm.id) if cantidad else []
    else:
        partes = [(lote_id or None, cantidad)] if cantidad else []
    contenido: dict[int, float] = {}
    estimado = False
    for lid, parte in partes:
        por_unidad, est = contenido_por_unidad(db, producto, lid)
        estimado |= est
        for i, c in por_unidad.items():
            contenido[i] = contenido.get(i, 0) + c * parte
    return {"almacen": alm.nombre, "almacen_id": alm.id, "stock": calcular_stock(db, producto.id, alm.id),
            "lotes": lotes, "estimado": estimado,
            "contenido": [{"insumo_id": i, "nombre": db.get(Producto, i).nombre, "unidad": db.get(Producto, i).unidad,
                           "fiscalizado": db.get(Producto, i).fiscalizado, "cantidad": round(c, 6)}
                          for i, c in sorted(contenido.items(), key=lambda x: db.get(Producto, x[0]).nombre)]}


def consumos_de_produccion(db: Session, producto: Producto, cantidad: float, almacen_id: int | None = None) -> list:
    """Insumos que gasta producir esa cantidad: [(insumo, cantidad a descontar, stock en el almacén)]."""
    lineas = db.scalars(select(RecetaInsumo).where(RecetaInsumo.producto_id == producto.id)).all()
    tandas = cantidad / (producto.rinde or 1)
    resultado = []
    for linea in lineas:
        insumo = db.get(Producto, linea.insumo_id)
        if not insumo.activo:
            raise HTTPException(400, f"La receta usa {insumo.nombre}, que está desactivado. Revisa la receta.")
        resultado.append((insumo, round(linea.cantidad * tandas, 4), calcular_stock(db, insumo.id, almacen_id)))
    return resultado


# ---------- Recetas ----------
@app.get("/productos/{producto_id}/receta")
def ver_receta(producto_id: int, almacen_id: int | None = None, db: Session = Depends(get_db),
               usuario: Usuario = Depends(usuario_actual)):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    lineas = db.execute(
        select(RecetaInsumo, Producto).join(Producto, Producto.id == RecetaInsumo.insumo_id)
        .where(RecetaInsumo.producto_id == producto_id).order_by(Producto.nombre)
    ).all()
    insumos = [
        {"insumo_id": i.id, "codigo": i.codigo, "nombre": i.nombre, "unidad": i.unidad,
         "cantidad": l.cantidad, "stock": calcular_stock(db, i.id, almacen_id), "activo": i.activo,
         **({"costo": i.costo, "subtotal": numeros.dinero(l.cantidad * i.costo)} if es_admin(usuario) else {})}
        for l, i in lineas
    ]
    respuesta = {"producto_id": producto.id, "nombre": producto.nombre, "unidad": producto.unidad,
                 "rinde": producto.rinde, "insumos": insumos}
    if es_admin(usuario):
        costo_tanda = sum(l.cantidad * i.costo for l, i in lineas)
        respuesta |= {"costo_tanda": numeros.dinero(costo_tanda),
                      "costo_unidad": numeros.costo(costo_tanda / (producto.rinde or 1))}
    return respuesta


@app.put("/productos/{producto_id}/receta")
def guardar_receta(
    producto_id: int, datos: RecetaNueva, db: Session = Depends(get_db),
    usuario: Usuario = Depends(solo_admin),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if datos.rinde <= 0:
        raise HTTPException(400, "Indica cuántas unidades rinde una tanda")
    ids = [l.insumo_id for l in datos.insumos]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Hay insumos repetidos en la receta")
    for l in datos.insumos:
        insumo = db.get(Producto, l.insumo_id)
        if not insumo:
            raise HTTPException(400, "Uno de los insumos no existe")
        if insumo.id == producto_id:
            raise HTTPException(400, "Un producto no puede ser insumo de sí mismo")
        if not insumo.activo:
            raise HTTPException(400, f"{insumo.nombre} está desactivado")
        if l.cantidad <= 0:
            raise HTTPException(400, f"Indica cuánto {insumo.nombre} lleva una tanda")
    db.execute(delete(RecetaInsumo).where(RecetaInsumo.producto_id == producto_id))
    db.add_all(RecetaInsumo(producto_id=producto_id, insumo_id=l.insumo_id, cantidad=l.cantidad)
               for l in datos.insumos)
    producto.rinde = datos.rinde
    if not producto.costo and ids:
        # Todavía sin costo (no se produjo nunca): se toma el de la receta, así el valor del inventario
        # no sale en cero. Con la primera producción se calcula con lo que de verdad se gastó.
        costos = {i.id: i.costo for i in db.scalars(select(Producto).where(Producto.id.in_(ids)))}
        producto.costo = round(sum(l.cantidad * (costos.get(l.insumo_id) or 0) for l in datos.insumos) / datos.rinde, 6)
    nombres = {i.id: i.nombre for i in db.scalars(select(Producto).where(Producto.id.in_(ids)))} if ids else {}
    detalle = ", ".join(f"{l.cantidad:g} {nombres.get(l.insumo_id, '?')}" for l in datos.insumos) or "sin insumos"
    registrar(db, usuario, "producto", f"Cambió la receta de {producto.codigo} {producto.nombre} "
                                       f"(rinde {datos.rinde:g} {producto.unidad} por tanda): {detalle}")
    db.commit()
    return ver_receta(producto_id, db=db, usuario=usuario)


async def avisar_cambio_stock(producto: Producto, antes_stock: float, nuevo_stock: float):
    await gestor.avisar({
        "evento": "stock_cambiado",
        "producto_id": producto.id,
        "stock": nuevo_stock,
    })
    # Avisar solo cuando el producto empeora de estado (ok -> bajo -> agotado)
    orden = {"ok": 0, "bajo": 1, "agotado": 2}
    antes = estado_stock(antes_stock, producto.stock_minimo)
    ahora = estado_stock(nuevo_stock, producto.stock_minimo)
    if orden[ahora] > orden[antes]:
        alerta = {
            "producto_id": producto.id,
            "codigo": producto.codigo,
            "producto": producto.nombre,
            "estado": ahora,
            "stock": nuevo_stock,
            "stock_minimo": producto.stock_minimo,
            "unidad": producto.unidad,
        }
        await gestor.avisar({"evento": "alerta_stock", **alerta})
        programar_correo(alerta)


# ---------- Avisos por correo ----------
# Las alertas se juntan unos segundos: si varios productos bajan a la vez (una producción,
# un conteo), sale un solo correo con todos.
ESPERA_CORREO = 8
alertas_pendientes: dict[int, dict] = {}
tarea_correo: asyncio.Task | None = None


def programar_correo(alerta: dict):
    global tarea_correo
    if not correo.leer()["activo"]:
        return
    alertas_pendientes[alerta["producto_id"]] = alerta   # si el mismo producto empeora dos veces, vale la última
    if tarea_correo is None or tarea_correo.done():
        tarea_correo = asyncio.create_task(enviar_correo_luego())


async def enviar_correo_luego():
    await asyncio.sleep(ESPERA_CORREO)
    await asyncio.to_thread(enviar_alertas_pendientes)


def enviar_alertas_pendientes():
    """Envía en un solo correo las alertas acumuladas. Si falla, queda anotado para el administrador."""
    if not alertas_pendientes:
        return
    alertas = sorted(alertas_pendientes.values(), key=lambda a: (a["estado"] != "agotado", a["producto"]))
    alertas_pendientes.clear()
    config = correo.leer()
    if not config["activo"]:
        return
    try:
        correo.enviar(*correo.correo_alertas(alertas, config["enlace"]), config=config)
        correo.anotar(None)
    except correo.ErrorCorreo as e:
        print(f"No se pudo enviar el aviso por correo: {e}")
        correo.anotar(str(e))


@app.post("/movimientos/{movimiento_id}/anular")
async def anular_movimiento(
    movimiento_id: int, datos: Anulacion, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    # Con el bloqueo tomado, dos personas no pueden anular el mismo movimiento a la vez
    bloquear_escritura(db)
    m = db.get(Movimiento, movimiento_id)
    if not m:
        raise HTTPException(404, "Movimiento no encontrado")
    if m.anulado:
        raise HTTPException(400, "Este movimiento ya fue anulado")
    if m.origen_id is not None:
        origen = db.get(Movimiento, m.origen_id)
        if origen and origen.tipo == "traslado":
            raise HTTPException(400, "Este movimiento es parte de un traslado: anula la salida del traslado "
                                     "(en el almacén de origen) y se deshace completo.")
        if origen and origen.tipo == "devolucion":
            raise HTTPException(400, "Este movimiento es parte de una devolución: anula la devolución "
                                     "y se deshace completa.")
        raise HTTPException(400, "Este consumo es parte de una producción: anula la producción y se "
                                 "devolverán todos sus insumos.")
    if not puede_anular(m, usuario):
        raise HTTPException(403, "Solo puedes anular tus propios movimientos de los últimos "
                                 "30 minutos. Pide al administrador que lo anule.")
    motivo = datos.motivo.strip()
    if len(motivo) < 3:
        raise HTTPException(400, "Escribe por qué se anula el movimiento")

    # Algo desactivado queda sin stock: anular no puede devolverle unidades
    for c in [m, *db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()]:
        prod = db.get(Producto, c.producto_id)
        if not prod.activo:
            raise HTTPException(400, f"{prod.nombre} está desactivado. Reactívalo antes de anular este movimiento.")
        alm = db.get(Almacen, c.almacen_id) if c.almacen_id is not None else None
        if alm and not alm.activo:
            raise HTTPException(400, f"El almacén {alm.nombre} está desactivado. Reactívalo antes de anular este movimiento.")

    producto = db.get(Producto, m.producto_id)
    stock_actual = calcular_stock(db, producto.id)
    # Lo que se deshace del mismo producto (la parte con fallas de una devolución, lo reprocesado)
    nuevo_stock = stock_actual - m.cantidad - sum(
        c.cantidad for c in db.scalars(select(Movimiento).where(
            Movimiento.origen_id == m.id, VIGENTE, Movimiento.producto_id == m.producto_id)))
    if nuevo_stock < -1e-9:
        raise HTTPException(400, f"No se puede anular: el stock de {producto.nombre} quedaría en "
                                 f"{nuevo_stock:g} {producto.unidad}, porque parte de esa entrada "
                                 "ya salió. Anula primero esas salidas.")
    # Lo que se anula no puede dejar en negativo un almacén ni un lote (también los de un traslado)
    for c in [m, *db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()]:
        if c.cantidad <= 0:
            continue
        prod = db.get(Producto, c.producto_id)
        if c.almacen_id is not None:
            en_alm = calcular_stock(db, c.producto_id, c.almacen_id)
            if en_alm - c.cantidad < -1e-9:
                alm = db.get(Almacen, c.almacen_id)
                raise HTTPException(400, f"No se puede anular: de {prod.nombre} ya salió parte de lo que entró a "
                                         f"{alm.nombre} (quedan {en_alm:g} {prod.unidad} ahí). Anula primero esas salidas.")
        if c.lote_id:
            en_lote = stock_de_lote(db, c.producto_id, c.lote_id, c.almacen_id)
            if en_lote - c.cantidad < -1e-9:
                lote = db.get(Lote, c.lote_id)
                raise HTTPException(400, f"No se puede anular: parte del lote {lote.codigo} ya salió "
                                         f"(quedan {en_lote:g} {prod.unidad}). Anula primero esas salidas.")

    # Si es una producción, se devuelven los insumos que consumió
    consumos = db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()
    devoluciones = []
    for c in [m, *consumos]:
        c.anulado = True
        c.anulado_por = usuario.nombre
        c.anulado_motivo = (motivo if c is m else f"se anuló la producción: {motivo}")[:200]
        c.anulado_fecha = datetime.now()
    for c in consumos:
        if c.producto_id == producto.id:
            continue
        insumo = db.get(Producto, c.producto_id)
        antes = calcular_stock(db, insumo.id)
        devoluciones.append((insumo, antes, antes - c.cantidad))
    registrar(db, usuario, "anulacion", f"Anuló {'+' if m.cantidad > 0 else '−'}{abs(m.cantidad):g} {producto.unidad} de "
                                        f"{producto.nombre} ({m.motivo}, del {m.fecha:%d/%m/%Y %H:%M}, registrado por "
                                        f"{m.usuario}). Motivo: {motivo}")
    db.commit()
    await avisar_cambio_stock(producto, stock_actual, nuevo_stock)
    for insumo, antes, despues in devoluciones:
        await avisar_cambio_stock(insumo, antes, despues)
    return {"producto": producto.nombre, "unidad": producto.unidad,
            "stock_anterior": stock_actual, "stock_actual": nuevo_stock}


@app.post("/conteo")
async def aplicar_conteo(
    datos: Conteo, db: Session = Depends(get_db),
    usuario: Usuario = Depends(solo_admin),
):
    """Ajusta el stock de cada producto contado para que coincida con lo que hay en el almacén."""
    if not datos.lineas:
        raise HTTPException(400, "No hay productos contados")
    ids = [l.producto_id for l in datos.lineas]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Hay productos repetidos en el conteo")

    bloquear_escritura(db)
    almacen = resolver_almacen(db, datos.almacen_id)
    productos = {}
    for l in datos.lineas:
        p = db.get(Producto, l.producto_id)
        if not p:
            raise HTTPException(404, "Uno de los productos ya no existe. Recarga la página.")
        if not p.activo:
            raise HTTPException(400, f"{p.nombre} está desactivado y no se puede ajustar")
        if l.contado < 0:
            raise HTTPException(400, f"La cantidad contada de {p.nombre} no puede ser negativa")
        productos[l.producto_id] = p

    # Si hubo entradas o salidas mientras se contaba, no se ajusta a ciegas
    actuales = {i: calcular_stock(db, i, almacen.id) for i in ids}
    totales = {i: calcular_stock(db, i) for i in ids}
    cambios = [
        {"producto_id": l.producto_id, "nombre": productos[l.producto_id].nombre,
         "esperado": l.esperado, "actual": actuales[l.producto_id]}
        for l in datos.lineas if abs(actuales[l.producto_id] - l.esperado) > 1e-9
    ]
    if cambios:
        raise HTTPException(409, {
            "mensaje": "Mientras contabas hubo movimientos en algunos productos. "
                       "Revisa esas cantidades y vuelve a aplicar.",
            "cambios": cambios,
        })

    nota = datos.nota.strip()
    motivo = ("ajuste por conteo físico" + (f": {nota}" if nota else ""))[:100]
    ajustes = []
    for l in datos.lineas:
        diferencia = l.contado - actuales[l.producto_id]
        if abs(diferencia) < 1e-9:
            continue
        p = productos[l.producto_id]
        # Con lotes: lo que falta se descuenta de lo que vence antes; lo que sobra queda "sin lote"
        partes = (repartir_por_lotes(db, p, -diferencia, almacen.id) if p.usa_lotes and diferencia < 0
                  else [(None, -diferencia)])
        # El primer conteo de un producto que nunca tuvo movimientos es su stock inicial, no un ajuste
        sin_movimientos = diferencia > 0 and db.scalar(select(Movimiento.id).where(
            Movimiento.producto_id == p.id, Movimiento.anulado.is_(False)).limit(1)) is None
        for lote_id, parte in partes:
            db.add(Movimiento(
                producto_id=l.producto_id, cantidad=-parte, motivo=MOTIVO_STOCK_INICIAL if sin_movimientos else motivo,
                usuario=usuario.nombre, usuario_id=usuario.id,
                costo_unitario=p.costo, lote_id=lote_id, almacen_id=almacen.id,
            ))
        ajustes.append((productos[l.producto_id], actuales[l.producto_id], l.contado, diferencia))
    detalle = "; ".join(f"{p.nombre}: {antes:g} → {ahora:g} {p.unidad}" for p, antes, ahora, _d in ajustes[:30])
    registrar(db, usuario, "conteo", f"Aplicó un conteo físico: {len(datos.lineas)} productos contados, "
                                     f"{len(ajustes)} ajustados" + (f". {detalle}" if detalle else "") +
                                     ("…" if len(ajustes) > 30 else ""))
    db.commit()

    for p, _antes, _ahora, dif in ajustes:
        await avisar_cambio_stock(p, totales[p.id], totales[p.id] + dif)
    return {
        "contados": len(datos.lineas),
        "ajustados": len(ajustes),
        "ajustes": [{"nombre": p.nombre, "unidad": p.unidad, "antes": antes, "ahora": ahora,
                     "diferencia": dif} for p, antes, ahora, dif in ajustes],
    }


@app.get("/productos/{producto_id}/detalle")
def detalle_producto(
    producto_id: int, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    movimientos = db.scalars(
        select(Movimiento).where(Movimiento.producto_id == producto_id, VIGENTE)
        .order_by(Movimiento.fecha, Movimiento.id)
    ).all()

    # Stock acumulado después de cada movimiento (últimos 200 puntos)
    serie, stock = [], 0
    for m in movimientos:
        stock += m.cantidad
        serie.append({"fecha": m.fecha.isoformat(timespec="minutes"), "stock": stock})
    return {
        "id": producto.id, "codigo": producto.codigo, "nombre": producto.nombre,
        "tipo": producto.tipo, "unidad": producto.unidad,
        "stock": stock, "stock_minimo": producto.stock_minimo,
        "estado": "nuevo" if not movimientos else estado_stock(stock, producto.stock_minimo),
        "activo": producto.activo,
        **(montos(producto, stock) if es_admin(usuario) else {}),
        "presentaciones": presentaciones_por_producto(db).get(producto.id, []),
        "usa_lotes": producto.usa_lotes,
        "lotes": lotes_con_stock(db, producto) if producto.usa_lotes else [],
        "almacenes": [{"id": a.id, "nombre": a.nombre, "stock": round(calcular_stock(db, producto.id, a.id), 6)}
                      for a in almacenes_activos(db)],
        "serie": serie[-200:],
        "ultimos": [
            {"fecha": m.fecha.strftime("%d/%m/%Y %H:%M"), "cantidad": m.cantidad,
             "motivo": m.motivo, "usuario": m.usuario,
             "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion,
             "lote": db.get(Lote, m.lote_id).codigo if m.lote_id else None}
            for m in reversed(movimientos[-5:])
        ],
    }


@app.get("/movimientos")
def listar_movimientos(
    desde: date | None = None, hasta: date | None = None, limite: int = 2000,
    db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual),
):
    """Movimientos entre dos fechas (ambas incluidas), del más reciente al más antiguo."""
    if desde and hasta and desde > hasta:
        raise HTTPException(400, "La fecha inicial no puede ser posterior a la final")
    limite = max(1, min(limite, 5000))
    consulta = (
        select(Movimiento, Producto, Proveedor.nombre)
        .join(Producto, Producto.id == Movimiento.producto_id)
        .outerjoin(Proveedor, Proveedor.id == Movimiento.proveedor_id)
        .order_by(Movimiento.fecha.desc(), Movimiento.id.desc())
    )
    if desde:
        consulta = consulta.where(Movimiento.fecha >= datetime.combine(desde, time.min))
    if hasta:
        consulta = consulta.where(Movimiento.fecha < datetime.combine(hasta + timedelta(days=1), time.min))
    # Se pide uno de más para saber si quedaron movimientos fuera del límite
    filas = db.execute(consulta.limit(limite + 1)).all()
    truncado = len(filas) > limite
    filas = filas[:limite]
    consulta_s, _stock, _estado = consulta_stock()
    stocks = {p.id: stock for p, stock, _u, _e in db.execute(consulta_s).all()}
    ids_lote = {m.lote_id for m, *_ in filas if m.lote_id}
    nombres_almacen = dict(db.execute(select(Almacen.id, Almacen.nombre)).all())
    lotes = dict(db.execute(select(Lote.id, Lote.codigo).where(Lote.id.in_(ids_lote))).all()) if ids_lote else {}
    return {"truncado": truncado, "limite": limite, "movimientos": [
        {
            "id": m.id,
            "fecha": m.fecha.strftime("%d/%m/%Y %H:%M"),
            "codigo": p.codigo,
            "producto": p.nombre,
            "cantidad": m.cantidad,
            "unidad": p.unidad,
            "motivo": m.motivo,
            "presentacion": m.presentacion,
            "cantidad_presentacion": m.cantidad_presentacion,
            "lote": lotes.get(m.lote_id),
            "lote_id": m.lote_id,
            "almacen": nombres_almacen.get(m.almacen_id),
            "proveedor": proveedor,
            "documento": m.documento or "",
            "cliente": m.cliente or "",
            # Si se anotó otro día (con fecha pasada): cuándo se anotó de verdad
            "registrado": m.registrado.strftime("%d/%m/%Y %H:%M")
                          if m.registrado and m.registrado.date() != m.fecha.date() else None,
            "usuario": m.usuario,
            "stock_producto": stocks.get(p.id, 0),
            "anulado": m.anulado,
            "anulado_por": m.anulado_por,
            "anulado_motivo": m.anulado_motivo,
            "anulado_fecha": m.anulado_fecha.strftime("%d/%m/%Y %H:%M") if m.anulado_fecha else None,
            "puede_anular": puede_anular(m, usuario),
            "origen_id": m.origen_id,
            **({"valor": numeros.dinero(abs(m.cantidad) * (m.costo_unitario if m.costo_unitario is not None else p.costo)),
                "precio_unitario": m.precio_unitario} if es_admin(usuario) else {}),
        }
        for m, p, proveedor in filas
    ]}


# ---------- Proveedores ----------
def limpiar_proveedor(datos: ProveedorNuevo) -> dict:
    limpio = {campo: getattr(datos, campo).strip() for campo in ("nombre", "ruc", "telefono", "contacto", "notas")}
    if not limpio["nombre"]:
        raise HTTPException(400, "El nombre del proveedor es obligatorio")
    if limpio["ruc"] and not (limpio["ruc"].isdigit() and len(limpio["ruc"]) == 11):
        raise HTTPException(400, "El RUC debe tener 11 números")
    return limpio


def nombre_libre(db: Session, nombre: str, excepto: int | None = None):
    otro = db.scalar(select(Proveedor).where(func.lower(Proveedor.nombre) == nombre.lower(),
                                             Proveedor.id != (excepto or 0)))
    if otro:
        raise HTTPException(400, f"Ya existe un proveedor llamado {otro.nombre}"
                                 + (" (está desactivado)" if not otro.activo else ""))


def datos_proveedor(p: Proveedor) -> dict:
    return {"id": p.id, "nombre": p.nombre, "ruc": p.ruc, "telefono": p.telefono,
            "contacto": p.contacto, "notas": p.notas, "activo": p.activo}


@app.get("/proveedores")
def listar_proveedores(
    dias: int = 30, db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual),
):
    """Todos ven la lista (para elegir en una compra); el admin además ve lo comprado en el período."""
    proveedores = db.scalars(select(Proveedor).order_by(Proveedor.nombre)).all()
    if not es_admin(usuario):
        return [{"id": p.id, "nombre": p.nombre, "activo": p.activo} for p in proveedores]
    desde = datetime.combine(datetime.now().date() - timedelta(days=max(1, min(dias, 365)) - 1), time.min)
    costo = func.coalesce(Movimiento.costo_unitario, Producto.costo)
    totales = {
        pid: (n, total, ultima)
        for pid, n, total, ultima in db.execute(
            select(Movimiento.proveedor_id, func.count(Movimiento.id),
                   func.coalesce(func.sum(Movimiento.cantidad * costo), 0), func.max(Movimiento.fecha))
            .join(Producto, Producto.id == Movimiento.producto_id)
            .where(VIGENTE, Movimiento.proveedor_id.is_not(None), Movimiento.fecha >= desde)
            .group_by(Movimiento.proveedor_id)
        ).all()
    }
    habituales = dict(db.execute(
        select(Producto.proveedor_id, func.count(Producto.id))
        .where(Producto.proveedor_id.is_not(None), Producto.activo.is_(True))
        .group_by(Producto.proveedor_id)
    ).all())
    return [
        {**datos_proveedor(p),
         "compras": totales.get(p.id, (0, 0, None))[0],
         "total": numeros.dinero(totales.get(p.id, (0, 0, None))[1]),
         "ultima_compra": totales[p.id][2].strftime("%d/%m/%Y") if p.id in totales else None,
         "productos": habituales.get(p.id, 0)}
        for p in proveedores
    ]


@app.post("/proveedores")
def crear_proveedor(datos: ProveedorNuevo, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    limpio = limpiar_proveedor(datos)
    nombre_libre(db, limpio["nombre"])
    proveedor = Proveedor(**limpio)
    db.add(proveedor)
    registrar(db, admin, "proveedor", f"Creó el proveedor {proveedor.nombre}")
    db.commit()
    return datos_proveedor(proveedor)


@app.put("/proveedores/{proveedor_id}")
def editar_proveedor(
    proveedor_id: int, datos: ProveedorNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    proveedor = db.get(Proveedor, proveedor_id)
    if not proveedor:
        raise HTTPException(404, "Proveedor no encontrado")
    limpio = limpiar_proveedor(datos)
    nombre_libre(db, limpio["nombre"], excepto=proveedor_id)
    cambios = diferencias({c: getattr(proveedor, c) for c in limpio}, limpio,
                          {"nombre": "nombre", "ruc": "RUC", "telefono": "teléfono", "contacto": "contacto", "notas": "notas"})
    if cambios:
        registrar(db, admin, "proveedor", f"Editó al proveedor {proveedor.nombre}. " + "; ".join(cambios))
    for campo, valor in limpio.items():
        setattr(proveedor, campo, valor)
    db.commit()
    return datos_proveedor(proveedor)


@app.post("/proveedores/{proveedor_id}/activo")
def cambiar_activo_proveedor(
    proveedor_id: int, datos: EstadoActivo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    proveedor = db.get(Proveedor, proveedor_id)
    if not proveedor:
        raise HTTPException(404, "Proveedor no encontrado")
    if proveedor.activo != datos.activo:
        registrar(db, admin, "proveedor", f"{'Reactivó' if datos.activo else 'Desactivó'} al proveedor {proveedor.nombre}")
    proveedor.activo = datos.activo
    db.commit()
    return datos_proveedor(proveedor)


@app.get("/proveedores/{proveedor_id}/compras")
def compras_de_proveedor(
    proveedor_id: int, dias: int = 30, db: Session = Depends(get_db),
    _: Usuario = Depends(solo_admin),
):
    proveedor = db.get(Proveedor, proveedor_id)
    if not proveedor:
        raise HTTPException(404, "Proveedor no encontrado")
    desde = datetime.combine(datetime.now().date() - timedelta(days=max(1, min(dias, 365)) - 1), time.min)
    filas = db.execute(
        select(Movimiento, Producto)
        .join(Producto, Producto.id == Movimiento.producto_id)
        .where(Movimiento.proveedor_id == proveedor_id, VIGENTE, Movimiento.fecha >= desde)
        .order_by(Movimiento.fecha.desc())
    ).all()
    compras = [
        {"fecha": m.fecha.strftime("%d/%m/%Y %H:%M"), "producto": p.nombre, "codigo": p.codigo,
         "cantidad": m.cantidad, "unidad": p.unidad,
         "costo_unitario": m.costo_unitario if m.costo_unitario is not None else p.costo,
         "total": numeros.dinero(m.cantidad * (m.costo_unitario if m.costo_unitario is not None else p.costo)),
         "usuario": m.usuario}
        for m, p in filas
    ]
    productos = db.scalars(select(Producto).where(Producto.proveedor_id == proveedor_id,
                                                  Producto.activo.is_(True)).order_by(Producto.nombre)).all()
    return {**datos_proveedor(proveedor), "compras": compras,
            "total": numeros.dinero(sum(c["total"] for c in compras)),
            "productos": [{"codigo": p.codigo, "nombre": p.nombre} for p in productos]}


# ---------- Reportes ----------
@app.get("/reportes/stock-bajo")
def reporte_stock_bajo(
    tipo: str | None = None, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    consulta, stock, estado = consulta_stock()
    consulta = consulta.where(estado.in_(ALARMAS), Producto.activo.is_(True))
    if tipo:
        consulta = consulta.where(Producto.tipo == tipo)
    # Primero los agotados, luego los que están más lejos de su mínimo
    consulta = consulta.order_by(
        case((estado == "agotado", 0), else_=1),
        (stock - Producto.stock_minimo),
        Producto.codigo,
    )
    filas = db.execute(consulta).all()
    productos = [
        {
            "id": p.id,
            "codigo": p.codigo,
            "nombre": p.nombre,
            "tipo": p.tipo,
            "unidad": p.unidad,
            "stock": stock_p,
            "stock_minimo": p.stock_minimo,
            "faltante": max(p.stock_minimo - stock_p, 0),
            "estado": estado_p,
            "ultimo_movimiento": ultimo.strftime("%d/%m/%Y %H:%M") if ultimo else None,
            **({"costo": p.costo, "costo_reponer": numeros.dinero(max(p.stock_minimo - stock_p, 0) * p.costo)}
               if es_admin(usuario) else {}),
        }
        for p, stock_p, ultimo, estado_p in filas
    ]
    respuesta = {
        "agotados": sum(1 for x in productos if x["estado"] == "agotado"),
        "bajos": sum(1 for x in productos if x["estado"] == "bajo"),
        "productos": productos,
    }
    if es_admin(usuario):
        respuesta["costo_reponer"] = numeros.dinero(sum(x["costo_reponer"] for x in productos))
    return respuesta


@app.get("/fiscalizados")
def pagina_fiscalizados(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("fiscalizados.html")


@app.get("/reportes/fiscalizados")
def reporte_fiscalizados(desde: date | None = None, hasta: date | None = None, db: Session = Depends(get_db),
                         _: Usuario = Depends(usuario_actual)):
    """Insumos fiscalizados en un período: stock inicial, compras, consumo real en producción, otras
    entradas y salidas, stock final, y la materia prima que volvió dentro de lo reprocesado.

    Lo reprocesado ya se descontó cuando se fabricó el lote original: se muestra aparte y no se
    suma al consumo, así no se cuenta dos veces."""
    hoy = date.today()
    desde = desde or hoy.replace(day=1)
    hasta = hasta or hoy
    if hasta < desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    if (hasta - desde).days > 3660:
        raise HTTPException(400, "Elige un período de hasta 10 años")
    ini = datetime.combine(desde, datetime.min.time())
    fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time())
    insumos = db.scalars(select(Producto).where(Producto.fiscalizado).order_by(Producto.nombre)).all()
    ids = [p.id for p in insumos]
    es_consumo = Movimiento.origen_id.is_not(None) & (Movimiento.tipo == "consumo")

    def sumar(*condiciones):
        return dict(db.execute(select(Movimiento.producto_id, func.sum(Movimiento.cantidad))
                               .where(Movimiento.producto_id.in_(ids), VIGENTE, *condiciones)
                               .group_by(Movimiento.producto_id)).all())

    en_periodo = (Movimiento.fecha >= ini, Movimiento.fecha < fin)
    # El «stock inicial» que se cargó al empezar a usar la app es stock inicial, aunque se haya cargado en este período
    inicial = sumar(or_(Movimiento.fecha < ini, and_(*en_periodo, Movimiento.tipo == "inicial")))
    final = sumar(Movimiento.fecha < fin)
    compras = sumar(*en_periodo, Movimiento.tipo == "compra", Movimiento.cantidad > 0)
    consumo = sumar(*en_periodo, es_consumo)
    otras_entradas = sumar(*en_periodo, NO_TRASLADO, Movimiento.cantidad > 0,
                           Movimiento.tipo.not_in(("compra", "inicial")))
    otras_salidas = sumar(*en_periodo, NO_TRASLADO, Movimiento.cantidad < 0, ~es_consumo)

    produccion = aliased(Movimiento)
    reprocesado = dict(db.execute(
        select(ReprocesoInsumo.insumo_id, func.sum(ReprocesoInsumo.cantidad))
        .join(produccion, produccion.id == ReprocesoInsumo.produccion_id)
        .where(ReprocesoInsumo.insumo_id.in_(ids), produccion.anulado.is_(False),
               produccion.fecha >= ini, produccion.fecha < fin)
        .group_by(ReprocesoInsumo.insumo_id)).all())

    # Detalle por producción: cuánto de cada fiscalizado fue nuevo y cuánto venía en lo reprocesado
    detalle: dict[int, dict] = {}
    for c in db.scalars(select(Movimiento).where(Movimiento.producto_id.in_(ids), VIGENTE, es_consumo, *en_periodo)):
        detalle.setdefault(c.origen_id, {}).setdefault(c.producto_id, [0.0, 0.0])[0] -= c.cantidad
    for r, p in db.execute(select(ReprocesoInsumo, produccion).join(produccion, produccion.id == ReprocesoInsumo.produccion_id)
                           .where(ReprocesoInsumo.insumo_id.in_(ids), produccion.anulado.is_(False),
                                  produccion.fecha >= ini, produccion.fecha < fin)):
        detalle.setdefault(p.id, {}).setdefault(r.insumo_id, [0.0, 0.0])[1] += r.cantidad
    producciones = []
    for pid, por_insumo in detalle.items():
        m = db.get(Movimiento, pid)
        hecho = db.get(Producto, m.producto_id)
        reproc = -sum(c.cantidad for c in db.scalars(select(Movimiento).where(
            Movimiento.origen_id == m.id, VIGENTE, Movimiento.producto_id == m.producto_id)))
        producciones.append({
            "id": m.id, "fecha": m.fecha.strftime("%d/%m/%Y"), "orden": m.fecha.isoformat(),
            "producto": hecho.nombre, "unidad": hecho.unidad, "cantidad": m.cantidad, "reprocesado": reproc,
            "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion,
            "lote": db.get(Lote, m.lote_id).codigo if m.lote_id else None, "lote_id": m.lote_id,
            "insumos": {str(i): {"nuevo": round(v[0], 6), "reprocesado": round(v[1], 6)} for i, v in por_insumo.items()}})
    producciones.sort(key=lambda x: x["orden"])
    r6 = lambda d, i, signo=1: round(signo * (d.get(i) or 0), 6)
    return {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "insumos": [{"id": p.id, "codigo": p.codigo, "nombre": p.nombre, "unidad": p.unidad, "activo": p.activo,
                     "stock_inicial": r6(inicial, p.id), "compras": r6(compras, p.id), "consumo": r6(consumo, p.id, -1),
                     "otras_entradas": r6(otras_entradas, p.id), "otras_salidas": r6(otras_salidas, p.id, -1),
                     "stock_final": r6(final, p.id), "reprocesado": r6(reprocesado, p.id)} for p in insumos],
        "producciones": producciones,
    }


@app.get("/reportes/resumen")
def reporte_resumen(
    dias: int = 14, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    dias = max(1, min(dias, 90))
    hoy = datetime.now().date()
    desde = hoy - timedelta(days=dias - 1)
    es_entrada = case((Movimiento.cantidad > 0, 1), else_=0)
    es_salida = case((Movimiento.cantidad < 0, 1), else_=0)

    # Cantidad de movimientos por día (no se suman cantidades: cada producto tiene su unidad).
    # Solo los que registró una persona: los insumos que descuenta sola una producción (u otro movimiento
    # que nace de uno principal) no se cuentan aparte, o «una producción» parecería cinco movimientos.
    dia = func.date(Movimiento.fecha)
    filas = db.execute(
        select(dia, func.sum(es_entrada), func.sum(es_salida))
        .where(Movimiento.fecha >= datetime.combine(desde, datetime.min.time()), VIGENTE, NO_TRASLADO,
               Movimiento.origen_id.is_(None))
        .group_by(dia)
    ).all()
    conteo = {f: (e or 0, s or 0) for f, e, s in filas}
    por_dia = []
    for i in range(dias):
        d = desde + timedelta(days=i)
        e, s_ = conteo.get(d.isoformat(), (0, 0))
        por_dia.append({"fecha": d.isoformat(), "entradas": e, "salidas": s_})

    # Productos con más movimientos en los últimos 30 días
    hace_30 = datetime.now() - timedelta(days=30)
    activos = db.execute(
        select(Producto.codigo, Producto.nombre, func.count(Movimiento.id).label("n"),
               func.sum(es_entrada), func.sum(es_salida))
        .join(Movimiento, Movimiento.producto_id == Producto.id)
        .where(Movimiento.fecha >= hace_30, VIGENTE, NO_TRASLADO)
        .group_by(Producto.id)
        .order_by(func.count(Movimiento.id).desc())
        .limit(5)
    ).all()

    _consulta, _stock, estado = consulta_stock()
    reponer = db.scalar(
        select(func.count()).select_from(
            _consulta.where(estado.in_(ALARMAS), Producto.activo.is_(True)).subquery())
    )
    total_productos = db.scalar(select(func.count(Producto.id)).where(Producto.activo.is_(True)))
    ultimos_7 = por_dia[-7:]
    respuesta = {
        "por_dia": por_dia,
        "hoy": {"entradas": por_dia[-1]["entradas"], "salidas": por_dia[-1]["salidas"]},
        "semana": {"entradas": sum(d["entradas"] for d in ultimos_7),
                   "salidas": sum(d["salidas"] for d in ultimos_7)},
        "reponer": reponer,
        "total_productos": total_productos,
        "activos": [
            {"codigo": c, "nombre": n, "movimientos": total, "entradas": e, "salidas": s_}
            for c, n, total, e, s_ in activos
        ],
    }
    if es_admin(usuario):
        respuesta["dinero"] = resumen_dinero(db, desde)
    return respuesta


@app.get("/primeros-pasos")
def primeros_pasos(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """Lo que falta para dejar el inventario listo (lo muestra el resumen a quien recién empieza)."""
    return {
        "productos": db.scalar(select(func.count(Producto.id)).where(Producto.activo.is_(True))) > 0,
        "stock": db.scalar(select(Movimiento.id).where(VIGENTE).limit(1)) is not None,
        "equipo": db.scalar(select(func.count(Usuario.id)).where(Usuario.activo.is_(True))) > 1,
        "correo": bool(correo.leer().get("activo")),
    }


def resumen_dinero(db: Session, desde) -> dict:
    """Valor del inventario y montos de compras y ventas desde una fecha (solo administrador)."""
    consulta, stock, _estado = consulta_stock()
    valor = sum(max(s, 0) * p.costo for p, s, _u, _e in db.execute(consulta.where(Producto.activo.is_(True))).all())
    sin_costo = db.scalar(select(func.count(Producto.id)).where(Producto.activo.is_(True), Producto.costo <= 0))
    inicio = datetime.combine(desde, time.min)
    # Los movimientos antiguos no guardaban costo/precio: se usa el actual del producto
    costo = func.coalesce(Movimiento.costo_unitario, Producto.costo)
    precio = func.coalesce(Movimiento.precio_unitario, Producto.precio)
    base = select().select_from(Movimiento).join(Producto, Producto.id == Movimiento.producto_id) \
        .where(VIGENTE, Movimiento.fecha >= inicio)
    compras = db.scalar(base.add_columns(func.coalesce(func.sum(Movimiento.cantidad * costo), 0))
                        .where(Movimiento.tipo == "compra", Movimiento.cantidad > 0))
    ventas = db.scalar(base.add_columns(func.coalesce(func.sum(-Movimiento.cantidad * precio), 0))
                       .where(Movimiento.tipo == "venta", Movimiento.cantidad < 0))
    return {"valor_inventario": numeros.dinero(valor), "compras": numeros.dinero(compras),
            "ventas": numeros.dinero(ventas), "productos_sin_costo": sin_costo}
