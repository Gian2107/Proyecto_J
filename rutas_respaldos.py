"""Rutas — Copias de seguridad: hacer, listar, copia externa y restaurar."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.put("/respaldos/externa")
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


@router.get("/respaldos")
def ver_respaldos(_: Usuario = Depends(solo_admin)):
    return estado_respaldos()


@router.post("/respaldos")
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


@router.get("/respaldos/lista")
def lista_respaldos(_: Usuario = Depends(solo_admin)):
    resultado = []
    for ruta in reversed(respaldo.copias()):
        fecha = datetime.fromtimestamp(ruta.stat().st_mtime)
        etiqueta = next((t for clave, t in ETIQUETAS_COPIA.items() if clave in ruta.stem), "")
        resultado.append({"archivo": ruta.name, "fecha": fecha.strftime("%d/%m/%Y %H:%M"),
                          "tamano_kb": round(ruta.stat().st_size / 1024), "etiqueta": etiqueta,
                          **respaldo.resumen_copia(ruta)})
    return resultado


@router.post("/respaldos/restaurar")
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
