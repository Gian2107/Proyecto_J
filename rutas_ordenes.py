"""Rutas — Órdenes de compra: salen del pedido sugerido, se imprimen para el proveedor y, cuando llega la
mercadería, la compra se registra desde la orden. Solo el administrador (llevan costos)."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


def numero_orden(n: int) -> str:
    return f"OC-{n:04d}"


def orden_a_dict(db: Session, o: OrdenCompra) -> dict:
    proveedor = db.get(Proveedor, o.proveedor_id) if o.proveedor_id else None
    lineas = []
    for l, p in db.execute(select(OrdenLinea, Producto).join(Producto, Producto.id == OrdenLinea.producto_id)
                           .where(OrdenLinea.orden_id == o.id).order_by(OrdenLinea.id)).all():
        lineas.append({"producto_id": p.id, "codigo": p.codigo, "nombre": p.nombre, "unidad": p.unidad,
                       "activo": p.activo, "cantidad": l.cantidad, "costo_unitario": l.costo_unitario,
                       "total": numeros.dinero(l.cantidad * l.costo_unitario)})
    return {
        "id": o.id, "numero": numero_orden(o.numero), "fecha": o.fecha.strftime("%d/%m/%Y %H:%M"),
        "proveedor_id": o.proveedor_id,
        "proveedor": {"nombre": proveedor.nombre, "ruc": proveedor.ruc, "telefono": proveedor.telefono,
                      "contacto": proveedor.contacto} if proveedor else None,
        "creada_por": o.creada_por, "nota": o.nota, "estado": o.estado,
        "cerrada_por": o.cerrada_por,
        "cerrada_fecha": o.cerrada_fecha.strftime("%d/%m/%Y %H:%M") if o.cerrada_fecha else None,
        "detalle_cierre": o.detalle_cierre,
        "lineas": lineas, "total": numeros.dinero(sum(l["total"] for l in lineas)),
    }


@router.get("/ordenes")
def pagina_o_lista_ordenes(request: Request, estado: str | None = None, db: Session = Depends(get_db)):
    """La página (si la pide el navegador) o la lista de órdenes, la más nueva primero."""
    usuario = usuario_desde_token(db, request.cookies.get(COOKIE))
    if "text/html" in request.headers.get("accept", ""):
        if not usuario:
            return RedirectResponse("/login")
        return pagina("ordenes.html") if usuario.rol == "admin" else RedirectResponse("/")
    if not usuario:
        raise HTTPException(401, "Inicia sesión")
    if usuario.rol != "admin":
        raise HTTPException(403, "Solo el administrador ve las órdenes de compra")
    consulta = select(OrdenCompra).order_by(OrdenCompra.numero.desc()).limit(300)
    if estado:
        consulta = consulta.where(OrdenCompra.estado == estado)
    return [orden_a_dict(db, o) for o in db.scalars(consulta)]


@router.get("/ordenes/{orden_id}")
def ver_orden(orden_id: int, db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    o = db.get(OrdenCompra, orden_id)
    if not o:
        raise HTTPException(404, "Orden no encontrada")
    return orden_a_dict(db, o)


@router.post("/ordenes")
async def crear_orden(datos: OrdenNueva, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    bloquear_escritura(db)   # dos órdenes a la vez no pueden tomar el mismo número
    proveedor_id = proveedor_valido(db, datos.proveedor_id)
    vistos = set()
    for l in datos.lineas:
        p = db.get(Producto, l.producto_id)
        if not p:
            raise HTTPException(400, "Uno de los productos ya no existe. Recarga la página.")
        if not p.activo:
            raise HTTPException(400, f"{p.nombre} está desactivado")
        if p.tipo == "terminado":
            raise HTTPException(400, f"{p.nombre} es un producto terminado: no se compra, se registra con su producción.")
        if p.id in vistos:
            raise HTTPException(400, f"{p.nombre} está dos veces en la orden: súmalos en una línea.")
        vistos.add(p.id)
    numero = (db.scalar(select(func.max(OrdenCompra.numero))) or 0) + 1
    orden = OrdenCompra(numero=numero, proveedor_id=proveedor_id, creada_por=admin.nombre,
                        nota=" ".join(datos.nota.split())[:300])
    db.add(orden)
    db.flush()
    for l in datos.lineas:
        db.add(OrdenLinea(orden_id=orden.id, producto_id=l.producto_id, cantidad=numeros.cantidad(l.cantidad),
                          costo_unitario=numeros.costo(l.costo_unitario)))
    db.flush()
    resultado = orden_a_dict(db, orden)
    registrar(db, admin, "orden", f"Emitió la orden de compra {resultado['numero']}"
              f"{' a ' + resultado['proveedor']['nombre'] if resultado['proveedor'] else ''}: "
              f"{len(datos.lineas)} {'producto' if len(datos.lineas) == 1 else 'productos'}, S/ {resultado['total']:,.2f}")
    db.commit()
    return resultado


def cerrar_orden(db: Session, orden_id: int, admin: Usuario, estado: str, detalle: str) -> OrdenCompra:
    bloquear_escritura(db)
    o = db.get(OrdenCompra, orden_id)
    if not o:
        raise HTTPException(404, "Orden no encontrada")
    if o.estado != "pendiente":
        raise HTTPException(400, f"La orden {numero_orden(o.numero)} ya está {o.estado}")
    o.estado, o.cerrada_por, o.cerrada_fecha = estado, admin.nombre, datetime.now()
    o.detalle_cierre = " ".join(detalle.split())[:200]
    return o


@router.post("/ordenes/{orden_id}/recibida")
def marcar_recibida(orden_id: int, datos: CierreOrden, db: Session = Depends(get_db),
                    admin: Usuario = Depends(solo_admin)):
    """Se llama después de registrar la compra desde la orden (la compra es la que mueve el stock)."""
    o = cerrar_orden(db, orden_id, admin, "recibida", datos.detalle)
    registrar(db, admin, "orden", f"Recibió la orden de compra {numero_orden(o.numero)}"
              + (f" (documento {o.detalle_cierre})" if o.detalle_cierre else ""))
    db.commit()
    return orden_a_dict(db, o)


@router.post("/ordenes/{orden_id}/anular")
def anular_orden(orden_id: int, datos: CierreOrden, db: Session = Depends(get_db),
                 admin: Usuario = Depends(solo_admin)):
    if len(datos.detalle.strip()) < 3:
        raise HTTPException(400, "Escribe por qué se anula la orden")
    o = cerrar_orden(db, orden_id, admin, "anulada", datos.detalle)
    registrar(db, admin, "orden", f"Anuló la orden de compra {numero_orden(o.numero)}. Motivo: {o.detalle_cierre}")
    db.commit()
    return orden_a_dict(db, o)
