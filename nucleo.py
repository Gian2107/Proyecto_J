"""Núcleo de la app: configuración, base de datos, sesión y permisos, modelos que recibe la API y
las funciones de ayuda que usan varias rutas. Aquí no hay rutas: están en rutas_*.py."""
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
                    Presentacion, Lote, Registro, Almacen, StockActual, ReprocesoInsumo, OrdenCompra, OrdenLinea,
                    Mezcla, MezclaUso)
from seguridad import hashear_clave, verificar_clave, nuevo_token
import respaldo
import correo
import numeros
import tipos
import excel
import licencia
import actualizacion
import nombre_red
from registro import log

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
    copia_previa = respaldo.hacer_respaldo("antes-de-actualizar")
    log.info(f"Actualizando la base de datos. Copia previa: {copia_previa}")
    actualizar_esquema()
    for numero in migrar():
        log.info(f"Migración {numero} aplicada")
preparar_stock()


INICIO = datetime.now()   # desde cuándo está funcionando (va en el reporte de estado)
NOMBRES_CAMPOS = {
    "cantidad": "la cantidad", "motivo": "el motivo", "stock_minimo": "el stock mínimo",
    "codigo": "el código", "nombre": "el nombre", "unidad": "la unidad", "tipo": "el tipo",
    "username": "el usuario", "clave": "la contraseña", "nueva": "la contraseña nueva",
    "actual": "la contraseña actual", "contado": "la cantidad contada", "nota": "la nota",
    "desde": "la fecha inicial", "hasta": "la fecha final", "rol": "el rol",
}


LIBRES_SIN_LICENCIA = ("/activar", "/licencia", "/recursos/", "/marca", "/manifest.json", "/sw.js",
                        "/favicon.ico", "/manual", "/version")


METODOS_QUE_CAMBIAN = ("POST", "PUT", "PATCH", "DELETE")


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
    categoria: str | None = Field(None, max_length=60)   # None = no se envió: al editar se conserva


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
    if datos.categoria is not None:
        limpio["categoria"] = " ".join(datos.categoria.split())[:60]
    return limpio


def unificar_categoria(db: Session, texto: str) -> str:
    """«detergentes» se guarda como «Detergentes» si esa ya existe: así no quedan dos categorías iguales."""
    if not texto:
        return ""
    clave = normalizar(texto)
    for existente in db.scalars(select(Producto.categoria).where(Producto.categoria != "").distinct()):
        if normalizar(existente) == clave:
            return existente
    return texto[:1].upper() + texto[1:]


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
    # Producción: lo que de verdad se echó (reemplaza a la receta). None = lo que dice la receta
    consumos_reales: list["ConsumoReal"] | None = Field(None, max_length=60)
    # Producción: porción de una mezcla separada que se agrega (kg). Lo que trae no se vuelve a descontar
    mezcla_id: int | None = None
    mezcla_peso: float | None = Field(None, allow_inf_nan=False, gt=0, le=MAX_CANTIDAD)


class ConsumoReal(BaseModel):
    insumo_id: int
    cantidad: float = Field(allow_inf_nan=False, ge=0, le=MAX_CANTIDAD)


class MezclaNueva(BaseModel):
    peso: float = Field(allow_inf_nan=False, gt=0, le=MAX_CANTIDAD)             # kg que se separaron
    insumos: list[ConsumoReal] = Field(min_length=1, max_length=60)          # lo que alcanzaron a echar
    almacen_insumos_id: int | None = None
    nota: str = Field("", max_length=200)
    fecha: date | None = None


class BajaMezcla(BaseModel):
    peso: float = Field(allow_inf_nan=False, gt=0, le=MAX_CANTIDAD)
    motivo: str = Field(max_length=200)


MovimientoNuevo.model_rebuild()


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


class Correccion(BaseModel):
    """Lo que se puede corregir de un movimiento sin anularlo. None = no se cambia."""
    cantidad: float | None = Field(None, gt=0, le=MAX_CANTIDAD, allow_inf_nan=False)  # sin signo: en su unidad
    documento: str | None = Field(None, max_length=60)
    cliente: str | None = Field(None, max_length=120)
    precio_unitario: float | None = Field(None, ge=0, le=1e9, allow_inf_nan=False)    # solo ventas, solo admin
    motivo: str = Field(max_length=200)


class LineaOrden(BaseModel):
    producto_id: int
    cantidad: float = Field(gt=0, le=MAX_CANTIDAD, allow_inf_nan=False)
    costo_unitario: float = Field(0, ge=0, le=MAX_PRECIO, allow_inf_nan=False)


class OrdenNueva(BaseModel):
    proveedor_id: int | None = None
    nota: str = Field("", max_length=300)
    lineas: list[LineaOrden] = Field(min_length=1, max_length=200)


class CierreOrden(BaseModel):
    detalle: str = Field("", max_length=200)   # N° de factura o guía al recibir; motivo al anular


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


# Tipos cuya cantidad se puede corregir: los que son un solo movimiento suelto. Una producción, un traslado o
# una devolución van unidos a otros movimientos, y un ajuste por conteo es una diferencia calculada:
# esos se anulan y se registran de nuevo.
CANTIDAD_CORREGIBLE = ("compra", "venta", "merma", "ajuste", "inicial", "otro")


def puede_corregir(m: Movimiento, usuario: Usuario) -> bool:
    """Las mismas reglas que para anular: el admin cualquiera; un operario los suyos de los últimos 30 minutos."""
    return puede_anular(m, usuario)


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
                   "fiscalizado": "fiscalizado", "categoria": "categoría"}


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
        log.error(f"No se pudo asignar el almacén principal: {e}")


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


class PaqueteActualizacion(BaseModel):
    nombre: str = Field(max_length=200)
    archivo: str = Field(max_length=56_000_000)     # base64
    confirmar: bool = False                          # False = solo revisar


class ClaveLicencia(BaseModel):
    clave: str = Field(max_length=2000)


# ---------- Primer uso: si no hay usuarios, se configura la empresa y el administrador ----------
class ConfiguracionInicial(BaseModel):
    empresa: DatosEmpresa
    nombre: str = Field(max_length=100)      # del administrador
    username: str = Field(max_length=50)
    clave: str = Field(max_length=200)
    logo: LogoEmpresa | None = None


def hay_usuarios(db: Session) -> bool:
    return bool(db.scalar(select(func.count(Usuario.id))))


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
        # Con el registro por niveles (registro.py) el error viene marcado: «ERROR: …» o «AVISO: …»
        marcado = linea.startswith("ERROR: ")
        if linea.startswith(("ERROR: ", "AVISO: ")):
            linea = linea[len("ERROR: "):]
        baja = linea.lower()
        if not (marcado or any(p in baja for p in PALABRAS_ERROR)) or any(r in baja for r in RUIDO_LOG):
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
            log.error(f"No se pudo enviar el reporte de estado: {e}")


class ConfigReporte(BaseModel):
    activo: bool = False
    destino: str = Field("", max_length=120)
    frecuencia: str = "semanal"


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


ETIQUETAS_COPIA = {"antes-de-restaurar": "Antes de restaurar", "antes-de-actualizar": "Antes de actualizar la app"}


def copia_por_nombre(archivo: str) -> Path:
    """Solo se aceptan copias de la carpeta de respaldos, por su nombre exacto."""
    for ruta in respaldo.copias():
        if ruta.name == archivo:
            return ruta
    raise HTTPException(404, "No se encontró esa copia. Recarga la página.")


class Restauracion(BaseModel):
    archivo: str = Field(max_length=200)
    clave: str = Field(max_length=200)   # la del administrador, para confirmar


# ---------- Importar y exportar productos con Excel ----------
# (clave, encabezado, ancho de columna)
COLUMNAS_EXCEL = [
    ("codigo", "Código", 14), ("nombre", "Nombre", 36), ("tipo", "Tipo", 20), ("unidad", "Unidad", 11),
    ("minimo", "Stock mínimo", 13), ("stock", "Stock actual", 13), ("costo", "Costo (S/)", 12),
    ("precio", "Precio (S/)", 12), ("proveedor", "Proveedor", 28), ("categoria", "Categoría", 20),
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
    "categoria": "categoria", "familia": "categoria", "linea": "categoria", "rubro": "categoria", "grupo": "categoria",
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
    "• Categoría: para agrupar y filtrar (Detergentes, Envases, Químicos…). Opcional.",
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
    categorias = {normalizar(c): c for c in db.scalars(select(Producto.categoria).where(Producto.categoria != "").distinct())}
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

        if celda("categoria"):
            if len(celda("categoria")) > 60:
                errores.append("la categoría tiene más de 60 caracteres")
            else:
                texto = " ".join(celda("categoria").split())
                valores["categoria"] = categorias.get(normalizar(texto)) or texto[:1].upper() + texto[1:]
                categorias.setdefault(normalizar(texto), valores["categoria"])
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
                ("categoria", "categoría", p.categoria, lambda v: v),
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
                         costo=v.get("costo", 0), precio=v.get("precio", 0), proveedor_id=proveedor_id,
                         categoria=v.get("categoria", ""))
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
                                 ("minimo", "stock_minimo"), ("costo", "costo"), ("precio", "precio"),
                                 ("categoria", "categoria")):
                if clave in v:
                    setattr(p, campo, v[clave])
            if proveedor_id is not None:
                p.proveedor_id = proveedor_id
            p.activo = True


class ArchivoImportar(BaseModel):
    nombre: str = Field(max_length=200)                 # nombre del archivo: dice si es .xlsx o .csv
    archivo: str = Field(max_length=7_000_000)          # contenido en base64
    confirmar: bool = False                             # False = solo revisar; True = guardar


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


# ---------- Registro de cambios: consulta (solo administrador) ----------
TIPOS_REGISTRO = {"producto": "Productos", "anulacion": "Anulaciones", "conteo": "Conteos", "usuario": "Usuarios",
                  "correccion": "Correcciones", "orden": "Órdenes de compra", "mezcla": "Mezclas", "proveedor": "Proveedores", "empresa": "Empresa", "ajustes": "Ajustes", "copias": "Copias", "actualizacion": "Actualizaciones"}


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


def nombre_almacen_libre(db: Session, nombre: str, excepto: int | None = None) -> str:
    nombre = " ".join(nombre.split())
    if len(nombre) < 2:
        raise HTTPException(400, "Escribe el nombre del almacén")
    for a in db.scalars(select(Almacen)):
        if a.id != excepto and normalizar(a.nombre) == normalizar(nombre):
            raise HTTPException(400, f"Ya existe el almacén {a.nombre}")
    return nombre


# ---------- Traslados entre almacenes ----------
class Traslado(BaseModel):
    cantidad: float = Field(gt=0, allow_inf_nan=False, le=MAX_CANTIDAD)
    desde_id: int
    hacia_id: int
    lote_id: int | None = None   # productos con lotes: de qué lote (0 = el stock sin lote)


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


# ---------- Mezclas separadas: tandas sin terminar que se agregan por porciones a otras producciones ----------
def consumos_indicados(db: Session, producto: Producto, lineas: list[ConsumoReal], almacen_id: int | None) -> list:
    """Insumos que se echaron de verdad: [(insumo, cantidad, stock en el almacén)]. Las líneas en cero se ignoran."""
    resultado, vistos = [], set()
    for l in lineas:
        if l.cantidad <= 0:
            continue
        insumo = db.get(Producto, l.insumo_id)
        if not insumo or insumo.id == producto.id:
            raise HTTPException(400, "Uno de los insumos no es válido. Recarga la página.")
        if not insumo.activo:
            raise HTTPException(400, f"{insumo.nombre} está desactivado")
        if insumo.id in vistos:
            raise HTTPException(400, f"{insumo.nombre} está dos veces: súmalo en una línea")
        vistos.add(insumo.id)
        resultado.append((insumo, round(l.cantidad, 4), calcular_stock(db, insumo.id, almacen_id)))
    return resultado


def mezcla_vigente(db: Session, mezcla: Mezcla) -> bool:
    origen = db.get(Movimiento, mezcla.origen_id)
    return bool(origen) and not origen.anulado


def usado_de_mezcla(db: Session, mezcla_id: int) -> float:
    """Kg ya usados (en producciones no anuladas) o dados de baja."""
    produccion = aliased(Movimiento)
    total = db.scalar(select(func.coalesce(func.sum(MezclaUso.peso), 0.0))
                      .outerjoin(produccion, produccion.id == MezclaUso.produccion_id)
                      .where(MezclaUso.mezcla_id == mezcla_id,
                             or_(MezclaUso.produccion_id.is_(None), produccion.anulado.is_(False))))
    return round(total or 0, 6)


def contenido_de_mezcla(db: Session, mezcla: Mezcla) -> dict[int, float]:
    """Lo que lleva la mezcla entera: {insumo_id: cantidad}, de los consumos que se registraron al separarla."""
    total: dict[int, float] = {}
    for c in db.scalars(select(Movimiento).where(Movimiento.origen_id == mezcla.origen_id, VIGENTE)):
        total[c.producto_id] = total.get(c.producto_id, 0) - c.cantidad
    return total


def mezcla_a_dict(db: Session, mezcla: Mezcla) -> dict:
    usado = usado_de_mezcla(db, mezcla.id)
    contenido = []
    for insumo_id, c in sorted(contenido_de_mezcla(db, mezcla).items()):
        i = db.get(Producto, insumo_id)
        contenido.append({"insumo_id": i.id, "nombre": i.nombre, "unidad": i.unidad, "fiscalizado": i.fiscalizado,
                          "cantidad": round(c, 6), "por_kg": round(c / mezcla.peso, 6) if mezcla.peso else 0})
    usos = db.scalars(select(MezclaUso).where(MezclaUso.mezcla_id == mezcla.id).order_by(MezclaUso.id)).all()
    producto = db.get(Producto, mezcla.producto_id)
    # A qué lotes fue cada porción, y cuánto de cada insumo le llevó (por peso)
    en_lotes = []
    for u in usos:
        if u.produccion_id is None:
            continue
        p = db.get(Movimiento, u.produccion_id)
        if not p or p.anulado:
            continue
        en_lotes.append({"peso": u.peso, "fecha": p.fecha.strftime("%d/%m/%Y %H:%M"), "cantidad": p.cantidad,
                         "lote": db.get(Lote, p.lote_id).codigo if p.lote_id else None, "usuario": u.usuario,
                         "insumos": [{"nombre": c["nombre"], "unidad": c["unidad"], "fiscalizado": c["fiscalizado"],
                                      "cantidad": round(c["cantidad"] * u.peso / mezcla.peso, 6)} for c in contenido]})
    return {"id": mezcla.id, "codigo": mezcla.codigo, "producto_id": mezcla.producto_id,
            "producto": producto.nombre, "unidad": producto.unidad, "en_lotes": en_lotes,
            "fecha": mezcla.fecha.strftime("%d/%m/%Y %H:%M"), "usuario": mezcla.usuario, "nota": mezcla.nota,
            "peso": mezcla.peso, "usado": usado, "restante": round(max(mezcla.peso - usado, 0), 6),
            "vigente": mezcla_vigente(db, mezcla), "contenido": contenido,
            "bajas": [{"peso": u.peso, "motivo": u.motivo, "usuario": u.usuario, "fecha": u.fecha.strftime("%d/%m/%Y %H:%M")}
                      for u in usos if u.produccion_id is None]}


def preparar_mezcla(db: Session, producto: Producto, mezcla_id: int, peso: float | None) -> dict:
    """Revisa la porción de mezcla que se agrega a una producción y calcula qué insumos trae."""
    mezcla = db.get(Mezcla, mezcla_id)
    if not mezcla or mezcla.producto_id != producto.id or not mezcla_vigente(db, mezcla):
        raise HTTPException(400, "Esa mezcla separada no es de este producto o ya no existe. Recarga la página.")
    if not peso or peso <= 0:
        raise HTTPException(400, f"Indica cuántos kg de la mezcla {mezcla.codigo} se agregan")
    peso = round(peso, 6)
    queda = round(mezcla.peso - usado_de_mezcla(db, mezcla.id), 6)
    if peso > queda + 1e-9:
        raise HTTPException(400, f"De la mezcla {mezcla.codigo} solo quedan {queda:g} kg")
    parte = peso / mezcla.peso
    return {"mezcla": mezcla, "peso": peso, "queda": round(queda - peso, 6),
            "contenido": {i: c * parte for i, c in contenido_de_mezcla(db, mezcla).items()}}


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
        log.error(f"No se pudo enviar el aviso por correo: {e}")
        correo.anotar(str(e))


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
