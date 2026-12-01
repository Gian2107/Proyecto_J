"""Rutas — Proveedores y sus compras."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.get("/proveedores")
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


@router.post("/proveedores")
def crear_proveedor(datos: ProveedorNuevo, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    limpio = limpiar_proveedor(datos)
    nombre_libre(db, limpio["nombre"])
    proveedor = Proveedor(**limpio)
    db.add(proveedor)
    registrar(db, admin, "proveedor", f"Creó el proveedor {proveedor.nombre}")
    db.commit()
    return datos_proveedor(proveedor)


@router.put("/proveedores/{proveedor_id}")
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


@router.post("/proveedores/{proveedor_id}/activo")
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


@router.get("/proveedores/{proveedor_id}/compras")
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
