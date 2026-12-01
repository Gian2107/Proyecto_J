"""Rutas — Sesión, tiempo real (avisos en vivo) y usuarios."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.websocket("/ws")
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


# ---------- Sesión ----------
@router.post("/login")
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


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        sesion = db.get(Sesion, token)
        if sesion:
            db.delete(sesion)
            db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def quien_soy(usuario: Usuario = Depends(usuario_actual)):
    return {"username": usuario.username, "nombre": usuario.nombre, "rol": usuario.rol,
            "inactividad_minutos": round(INACTIVIDAD.total_seconds() / 60, 2),
            "dias_atras": DIAS_ATRAS}   # la pantalla usa el mismo límite que valida el servidor


@router.post("/me/clave")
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
@router.get("/usuarios")
def listar_usuarios(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return [
        {"id": u.id, "username": u.username, "nombre": u.nombre,
         "rol": u.rol, "activo": u.activo}
        for u in db.scalars(select(Usuario).order_by(Usuario.id)).all()
    ]


@router.post("/usuarios")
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


@router.put("/usuarios/{usuario_id}")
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


@router.post("/usuarios/{usuario_id}/clave")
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


@router.post("/usuarios/{usuario_id}/alternar")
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


@router.get("/registro")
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


@router.get("/registro-cambios")
def pagina_registro(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("registro.html")
