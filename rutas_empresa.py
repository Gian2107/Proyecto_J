"""Rutas — Páginas, marca de la empresa, licencia, actualizaciones y primer uso."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)
from registro import log

router = APIRouter()


@router.get("/marca")
def ver_marca(db: Session = Depends(get_db)):
    """Público: lo usa el inicio de sesión antes de entrar."""
    return datos_marca(db)


@router.get("/marca/logo")
def logo_marca(db: Session = Depends(get_db)):
    e = empresa_configurada(db)
    if e and e.logo:
        return Response(e.logo, media_type=e.logo_tipo, headers=SIN_CACHE)
    return FileResponse(RECURSOS / "logo-gva.jpg", media_type="image/jpeg", headers=SIN_CACHE)


@router.get("/marca/icono/{tam}")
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


@router.get("/manifest.json")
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


@router.get("/empresa")
def ver_empresa(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    return datos_empresa_admin(db)


@router.put("/empresa")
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


@router.put("/empresa/logo")
def guardar_logo(datos: LogoEmpresa, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    e = db.get(Empresa, 1)
    if not e or not e.nombre:
        raise HTTPException(400, "Primero guarda el nombre de la empresa")
    aplicar_logo(e, datos)
    registrar(db, admin, "empresa", f"Cambió el logo de la empresa (fondo {datos.fondo})")
    db.commit()
    return datos_empresa_admin(db)


@router.delete("/empresa/logo")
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
@router.get("/activar")
def pagina_activar():
    return pagina("activar.html")


@router.get("/manual")
def pagina_manual():
    """Manual de uso: público, para leerlo incluso antes de activar o de entrar."""
    return pagina("manual.html")


@router.get("/version")
def ver_version():
    """Público: con esto la pantalla (y el actualizador) saben qué versión está funcionando."""
    return {"version": version_app(), "nombre": actualizacion.nombre_actual()}


@router.get("/actualizacion")
def estado_actualizacion(_: Usuario = Depends(solo_admin)):
    return {"version": version_app(), "nombre": actualizacion.nombre_actual(),
            "instalada": actualizacion.raiz_instalada() is not None,
            "ultima": actualizacion.leer_estado(RUTA_BD.parent)}


@router.post("/actualizacion")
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
    log.info(f"Actualizando a la versión {manifiesto['version']}: el inventario se reinicia")
    apagar_pronto()
    return {**resumen, "reiniciando": True}


@router.get("/licencia")
def ver_licencia():
    """Público: lo usa la pantalla de activación (sin datos privados)."""
    return licencia.estado()


@router.post("/licencia")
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


@router.get("/bienvenida")
def pagina_bienvenida(db: Session = Depends(get_db)):
    if hay_usuarios(db):
        return RedirectResponse("/login")
    return pagina("bienvenida.html")


@router.post("/configuracion-inicial")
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


@router.get("/sw.js")
def service_worker():
    # Se sirve desde la raíz para que pueda atender todas las páginas de la app
    return FileResponse(BASE_DIR / "static" / "recursos" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@router.get("/favicon.ico")
def favicon(db: Session = Depends(get_db)):
    return icono_marca(64, db)


@router.get("/login")
def pagina_login(db: Session = Depends(get_db)):
    if not hay_usuarios(db):
        return RedirectResponse("/bienvenida")
    return pagina("login.html")


@router.get("/")
def inicio(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("index.html")


@router.get("/historial")
def pagina_historial(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("historial.html")


@router.get("/reportes")
def pagina_reportes(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("reportes.html")


@router.get("/resumen")
def pagina_resumen(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("resumen.html")


@router.get("/reporte")
def pagina_reporte(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("reporte.html")


@router.get("/compras")
def pagina_proveedores(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("proveedores.html")


@router.get("/conteo")
def pagina_conteo(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("conteo.html")


@router.get("/admin")
def pagina_admin(request: Request, db: Session = Depends(get_db)):
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if not usuario:
        return RedirectResponse("/login")
    if usuario.rol != "admin":
        return RedirectResponse("/")
    return pagina("admin.html")
