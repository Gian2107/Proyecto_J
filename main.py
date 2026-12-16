"""Arranque de la app: crea la app web, sus filtros (licencia, mismo origen, errores en palabras) y conecta
las rutas. Lo común está en nucleo.py y cada tema de rutas en su archivo rutas_*.py."""
from nucleo import *  # noqa: F401,F403  (lo común: también queda a mano como main.xxx)
from registro import log

async def respaldos_periodicos():
    """Revisa cada hora si toca hacer la copia diaria de la base de datos y el reporte de estado."""
    while True:
        try:
            ruta = await asyncio.to_thread(respaldo.respaldar_si_toca)
            if ruta:
                log.info(f"Respaldo guardado en {ruta}")
        except Exception as e:
            log.error(f"No se pudo hacer el respaldo: {e}")
        try:
            ruta = await asyncio.to_thread(respaldo.externa_si_toca)
            if ruta:
                log.info(f"Copia externa guardada en {ruta}")
        except Exception as e:
            log.error(f"No se pudo hacer la copia externa: {e}")
        try:
            await asyncio.to_thread(avisar_problemas_copias)
        except Exception as e:
            log.error(f"No se pudo avisar de los problemas de las copias: {e}")
        try:
            await asyncio.to_thread(enviar_reporte_si_toca)
        except Exception as e:
            log.error(f"No se pudo enviar el reporte de estado: {e}")
        await asyncio.sleep(3600)


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    # La empresa toma el nombre y RUC de la licencia (una licencia rara nunca impide arrancar)
    try:
        with SessionLocal() as db:
            aplicar_licencia(db)
    except Exception as e:
        log.error(f"No se pudo aplicar la licencia: {e}")
    asignar_almacen_principal()
    nombre_red.iniciar()   # http://inventario.local en la red (solo la app instalada)
    tarea = asyncio.create_task(respaldos_periodicos())
    yield
    tarea.cancel()


app = FastAPI(lifespan=ciclo_de_vida)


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


@app.middleware("http")
async def cabeceras_de_seguridad(request: Request, call_next):
    """Le dicen al navegador qué puede cargar cada página: solo lo de esta app (y las fuentes de Google).
    Si alguien lograra meter código en una página, no podría traer scripts de otro sitio ni mandar datos
    afuera, y la app no se puede mostrar dentro de otra página (para engañar con clics)."""
    respuesta = await call_next(request)
    host = request.headers.get("host", "")
    politica = "; ".join([
        "default-src 'self'",
        # Solo código de archivos de la app (static/recursos): nada escrito dentro de las páginas ni onclick.
        # Si alguien lograra meter HTML en una página, su <script> o su onerror="…" no se ejecutaría.
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' data: blob:",   # logos subidos y vistas previas
        # Lo en vivo (WebSocket) va al mismo equipo: algunos navegadores no lo incluyen en 'self'
        f"connect-src 'self' ws://{host} wss://{host}" if host else "connect-src 'self'",
        "worker-src 'self'", "manifest-src 'self'", "object-src 'none'",
        "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'",
    ])
    respuesta.headers.setdefault("Content-Security-Policy", politica)
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("X-Frame-Options", "DENY")
    respuesta.headers.setdefault("Referrer-Policy", "same-origin")
    return respuesta


app.mount("/recursos", StaticFiles(directory=BASE_DIR / "static" / "recursos"), name="recursos")


# ---------- Rutas, por tema (en el mismo orden que antes: el orden decide cuál responde) ----------
import rutas_cuentas  # noqa: E402
import rutas_empresa  # noqa: E402
import rutas_avisos  # noqa: E402
import rutas_respaldos  # noqa: E402
import rutas_productos  # noqa: E402
import rutas_almacenes  # noqa: E402
import rutas_movimientos  # noqa: E402
import rutas_historial  # noqa: E402
import rutas_proveedores  # noqa: E402
import rutas_ordenes  # noqa: E402
import rutas_mezclas  # noqa: E402
import rutas_reportes  # noqa: E402

app.include_router(rutas_cuentas.router)
app.include_router(rutas_empresa.router)
app.include_router(rutas_avisos.router)
app.include_router(rutas_respaldos.router)
app.include_router(rutas_productos.router)
app.include_router(rutas_almacenes.router)
app.include_router(rutas_movimientos.router)
app.include_router(rutas_historial.router)
app.include_router(rutas_proveedores.router)
app.include_router(rutas_ordenes.router)
app.include_router(rutas_mezclas.router)
app.include_router(rutas_reportes.router)
