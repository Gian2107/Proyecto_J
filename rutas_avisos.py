"""Rutas — Avisos por correo, reporte de estado al proveedor y conexión de celulares."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.get("/correo")
def ver_config_correo(_: Usuario = Depends(solo_admin)):
    return config_publica(correo.leer())


@router.put("/correo")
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


@router.post("/correo/prueba")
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


@router.get("/reporte-estado")
def ver_reporte_estado(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """La configuración y EXACTAMENTE lo que se enviaría ahora, para que el cliente lo vea."""
    c = correo.leer()
    return {**config_reporte(), "vista": datos_reporte_estado(db, DIAS_REPORTE.get(c["reporte_frecuencia"], 7))}


@router.put("/reporte-estado")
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


@router.post("/reporte-estado/enviar")
async def enviar_reporte_ahora(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    try:
        await asyncio.to_thread(enviar_reporte, db)
    except correo.ErrorCorreo as e:
        raise HTTPException(400, str(e))
    return config_reporte()


@router.get("/red")
def direccion_red(request: Request, _: Usuario = Depends(solo_admin)):
    puerto = request.url.port or 80
    ip = ip_local()
    return {"celulares": f"http://{ip}:{puerto}" if ip else None, "esta_pc": f"http://localhost:{puerto}",
            "nombre": nombre_red.direccion(puerto)}


@router.get("/acceso-pc")
def descargar_acceso_pc(request: Request, _: Usuario = Depends(usuario_actual)):
    texto = ACCESO_PC_BAT.replace("__URL__", direccion_para_pcs(request))
    return Response(texto.replace("\n", "\r\n").encode("ascii"), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="Crear acceso Inventario.bat"',
                             "Cache-Control": "no-store"})
