from datetime import datetime, timedelta
from pathlib import Path

from fastapi import (
    FastAPI, Depends, HTTPException, Request, Response,
    WebSocket, WebSocketDisconnect,
)
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from database import Base, engine, SessionLocal
from models import Producto, Movimiento, Usuario, Sesion
from seguridad import hashear_clave, verificar_clave, nuevo_token

BASE_DIR = Path(__file__).parent
COOKIE = "sesion"
DURACION_SESION = timedelta(hours=12)
MAX_INTENTOS = 5
BLOQUEO = timedelta(minutes=10)

Base.metadata.create_all(engine)

app = FastAPI()
app.mount("/recursos", StaticFiles(directory=BASE_DIR / "static" / "recursos"), name="recursos")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- Autenticación ----------
intentos_fallidos: dict[str, list[datetime]] = {}


def revisar_bloqueo(username: str):
    ahora = datetime.now()
    recientes = [t for t in intentos_fallidos.get(username, []) if ahora - t < BLOQUEO]
    intentos_fallidos[username] = recientes
    if len(recientes) >= MAX_INTENTOS:
        raise HTTPException(429, "Demasiados intentos fallidos. Espera 10 minutos.")


def usuario_desde_token(db: Session, token: str | None) -> Usuario | None:
    if not token:
        return None
    sesion = db.get(Sesion, token)
    if not sesion:
        return None
    if datetime.now() - sesion.creada > DURACION_SESION:
        db.delete(sesion)
        db.commit()
        return None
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
class GestorConexiones:
    """Guarda a todos los que están conectados y les avisa de los cambios."""

    def __init__(self):
        self.conexiones: list[WebSocket] = []

    async def conectar(self, ws: WebSocket):
        await ws.accept()
        self.conexiones.append(ws)

    def desconectar(self, ws: WebSocket):
        if ws in self.conexiones:
            self.conexiones.remove(ws)

    async def avisar(self, mensaje: dict):
        for ws in list(self.conexiones):
            try:
                await ws.send_json(mensaje)
            except Exception:
                self.desconectar(ws)


gestor = GestorConexiones()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    db = SessionLocal()
    try:
        usuario = usuario_desde_token(db, ws.cookies.get(COOKIE))
    finally:
        db.close()
    if not usuario:
        await ws.close(code=1008)
        return
    await gestor.conectar(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        gestor.desconectar(ws)


# ---------- Modelos de datos que recibe la API ----------
class Credenciales(BaseModel):
    username: str
    clave: str


class UsuarioNuevo(BaseModel):
    username: str
    nombre: str
    clave: str
    rol: str = "operario"


class ClaveNueva(BaseModel):
    clave: str


class CambioClave(BaseModel):
    actual: str
    nueva: str


def validar_clave(clave: str):
    if len(clave) < 8:
        raise HTTPException(400, "La contraseña debe tener al menos 8 caracteres")


def cerrar_otras_sesiones(db: Session, usuario_id: int, conservar: str | None = None):
    """Obliga a volver a entrar en los demás dispositivos tras cambiar la contraseña."""
    for sesion in db.scalars(select(Sesion).where(Sesion.usuario_id == usuario_id)).all():
        if sesion.token != conservar:
            db.delete(sesion)


class ProductoNuevo(BaseModel):
    codigo: str
    nombre: str
    tipo: str = "insumo"
    unidad: str = "unidad"
    stock_minimo: float = 0


class MovimientoNuevo(BaseModel):
    cantidad: float
    motivo: str


def calcular_stock(db: Session, producto_id: int) -> float:
    return db.scalar(
        select(func.coalesce(func.sum(Movimiento.cantidad), 0))
        .where(Movimiento.producto_id == producto_id)
    )


def consulta_stock():
    """Productos con su stock, último movimiento y estado (agotado / bajo / ok)."""
    totales = (
        select(
            Movimiento.producto_id,
            func.sum(Movimiento.cantidad).label("stock"),
            func.max(Movimiento.fecha).label("ultimo"),
        )
        .group_by(Movimiento.producto_id)
        .subquery()
    )
    stock = func.coalesce(totales.c.stock, 0)
    estado = case(
        (stock <= 0, "agotado"),
        (stock <= Producto.stock_minimo, "bajo"),
        else_="ok",
    )
    return (
        select(Producto, stock.label("stock"), totales.c.ultimo, estado.label("estado"))
        .outerjoin(totales, totales.c.producto_id == Producto.id)
    ), stock, estado


def estado_stock(stock: float, minimo: float) -> str:
    if stock <= 0:
        return "agotado"
    if stock <= minimo:
        return "bajo"
    return "ok"


# ---------- Páginas ----------
def pagina(nombre: str) -> FileResponse:
    return FileResponse(BASE_DIR / "static" / nombre)


@app.get("/login")
def pagina_login():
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
def login(datos: Credenciales, response: Response, db: Session = Depends(get_db)):
    username = datos.username.strip().lower()
    revisar_bloqueo(username)
    usuario = db.scalar(select(Usuario).where(Usuario.username == username))
    if (not usuario or not usuario.activo
            or not verificar_clave(datos.clave, usuario.clave_hash)):
        intentos_fallidos.setdefault(username, []).append(datetime.now())
        raise HTTPException(401, "Usuario o contraseña incorrectos")
    intentos_fallidos.pop(username, None)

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
    return {"username": usuario.username, "nombre": usuario.nombre, "rol": usuario.rol}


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
    _: Usuario = Depends(solo_admin),
):
    username = datos.username.strip().lower()
    if not username or not datos.nombre.strip():
        raise HTTPException(400, "Usuario y nombre son obligatorios")
    validar_clave(datos.clave)
    if datos.rol not in ("admin", "operario"):
        raise HTTPException(400, "Rol no válido")
    if db.scalar(select(Usuario).where(Usuario.username == username)):
        raise HTTPException(400, "Ese usuario ya existe")
    db.add(Usuario(
        username=username, nombre=datos.nombre.strip(),
        clave_hash=hashear_clave(datos.clave), rol=datos.rol,
    ))
    db.commit()
    return {"ok": True}


@app.post("/usuarios/{usuario_id}/clave")
def cambiar_clave_usuario(
    usuario_id: int, datos: ClaveNueva, request: Request,
    db: Session = Depends(get_db), _: Usuario = Depends(solo_admin),
):
    usuario = db.get(Usuario, usuario_id)
    if not usuario:
        raise HTTPException(404, "Usuario no encontrado")
    validar_clave(datos.clave)
    usuario.clave_hash = hashear_clave(datos.clave)
    cerrar_otras_sesiones(db, usuario.id, conservar=request.cookies.get(COOKIE))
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
    db.commit()
    return {"activo": usuario.activo}


# ---------- Productos y movimientos ----------
@app.post("/productos")
async def crear_producto(
    datos: ProductoNuevo, db: Session = Depends(get_db),
    _: Usuario = Depends(solo_admin),
):
    existe = db.scalar(select(Producto).where(Producto.codigo == datos.codigo))
    if existe:
        raise HTTPException(400, "Ya existe un producto con ese código")
    producto = Producto(**datos.model_dump())
    db.add(producto)
    db.commit()
    db.refresh(producto)
    await gestor.avisar({"evento": "producto_nuevo", "producto_id": producto.id})
    return {"id": producto.id, "codigo": producto.codigo,
            "nombre": producto.nombre, "stock": 0}


@app.get("/productos")
def listar_productos(db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    consulta, _stock, _estado = consulta_stock()
    return [
        {
            "id": p.id,
            "codigo": p.codigo,
            "nombre": p.nombre,
            "tipo": p.tipo,
            "unidad": p.unidad,
            "stock": stock,
            "stock_minimo": p.stock_minimo,
            "estado": estado,
        }
        for p, stock, _ultimo, estado in db.execute(consulta.order_by(Producto.codigo)).all()
    ]


@app.post("/productos/{producto_id}/movimientos")
async def registrar_movimiento(
    producto_id: int, datos: MovimientoNuevo, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if datos.cantidad == 0:
        raise HTTPException(400, "La cantidad no puede ser cero")

    stock_actual = calcular_stock(db, producto_id)
    if stock_actual + datos.cantidad < 0:
        raise HTTPException(400, f"Stock insuficiente. Hay {stock_actual}")

    db.add(Movimiento(
        producto_id=producto_id, cantidad=datos.cantidad,
        motivo=datos.motivo, usuario=usuario.nombre,
    ))
    db.commit()

    nuevo_stock = stock_actual + datos.cantidad
    await gestor.avisar({
        "evento": "stock_cambiado",
        "producto_id": producto_id,
        "stock": nuevo_stock,
    })

    # Avisar solo cuando el producto empeora de estado (ok -> bajo -> agotado)
    orden = {"ok": 0, "bajo": 1, "agotado": 2}
    antes = estado_stock(stock_actual, producto.stock_minimo)
    ahora = estado_stock(nuevo_stock, producto.stock_minimo)
    if orden[ahora] > orden[antes]:
        await gestor.avisar({
            "evento": "alerta_stock",
            "producto_id": producto_id,
            "codigo": producto.codigo,
            "producto": producto.nombre,
            "estado": ahora,
            "stock": nuevo_stock,
            "stock_minimo": producto.stock_minimo,
            "unidad": producto.unidad,
        })
    return {
        "producto": producto.nombre,
        "stock_anterior": stock_actual,
        "stock_actual": nuevo_stock,
    }


@app.get("/movimientos")
def listar_movimientos(
    limite: int = 200, db: Session = Depends(get_db),
    _: Usuario = Depends(usuario_actual),
):
    filas = db.execute(
        select(Movimiento, Producto)
        .join(Producto, Producto.id == Movimiento.producto_id)
        .order_by(Movimiento.fecha.desc())
        .limit(limite)
    ).all()
    return [
        {
            "fecha": m.fecha.strftime("%d/%m/%Y %H:%M"),
            "codigo": p.codigo,
            "producto": p.nombre,
            "cantidad": m.cantidad,
            "unidad": p.unidad,
            "motivo": m.motivo,
            "usuario": m.usuario,
        }
        for m, p in filas
    ]


# ---------- Reportes ----------
@app.get("/reportes/stock-bajo")
def reporte_stock_bajo(
    tipo: str | None = None, db: Session = Depends(get_db),
    _: Usuario = Depends(usuario_actual),
):
    consulta, stock, estado = consulta_stock()
    consulta = consulta.where(estado != "ok")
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
        }
        for p, stock_p, ultimo, estado_p in filas
    ]
    return {
        "agotados": sum(1 for x in productos if x["estado"] == "agotado"),
        "bajos": sum(1 for x in productos if x["estado"] == "bajo"),
        "productos": productos,
    }
