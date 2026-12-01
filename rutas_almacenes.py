"""Rutas — Almacenes y traslados entre almacenes."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.get("/almacenes")
def listar_almacenes(db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    principal = almacen_principal(db)
    db.commit()
    return [datos_almacen(db, a, principal.id) for a in db.scalars(select(Almacen).order_by(Almacen.id))]


@router.post("/almacenes")
def crear_almacen(datos: AlmacenDatos, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    principal = almacen_principal(db)
    a = Almacen(nombre=nombre_almacen_libre(db, datos.nombre))
    db.add(a)
    registrar(db, admin, "ajustes", f"Creó el almacén {a.nombre}")
    db.commit()
    return datos_almacen(db, a, principal.id)


@router.put("/almacenes/{almacen_id}")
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


@router.post("/almacenes/{almacen_id}/activo")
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


@router.post("/productos/{producto_id}/traslados")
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
