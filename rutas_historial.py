"""Rutas — Anular, conteo físico, ficha del producto e historial de movimientos."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.post("/movimientos/{movimiento_id}/anular")
async def anular_movimiento(
    movimiento_id: int, datos: Anulacion, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    # Con el bloqueo tomado, dos personas no pueden anular el mismo movimiento a la vez
    bloquear_escritura(db)
    m = db.get(Movimiento, movimiento_id)
    if not m:
        raise HTTPException(404, "Movimiento no encontrado")
    if m.anulado:
        raise HTTPException(400, "Este movimiento ya fue anulado")
    if m.origen_id is not None:
        origen = db.get(Movimiento, m.origen_id)
        if origen and origen.tipo == "traslado":
            raise HTTPException(400, "Este movimiento es parte de un traslado: anula la salida del traslado "
                                     "(en el almacén de origen) y se deshace completo.")
        if origen and origen.tipo == "devolucion":
            raise HTTPException(400, "Este movimiento es parte de una devolución: anula la devolución "
                                     "y se deshace completa.")
        raise HTTPException(400, "Este consumo es parte de una producción: anula la producción y se "
                                 "devolverán todos sus insumos.")
    if not puede_anular(m, usuario):
        raise HTTPException(403, "Solo puedes anular tus propios movimientos de los últimos "
                                 "30 minutos. Pide al administrador que lo anule.")
    motivo = datos.motivo.strip()
    if len(motivo) < 3:
        raise HTTPException(400, "Escribe por qué se anula el movimiento")

    # Algo desactivado queda sin stock: anular no puede devolverle unidades
    for c in [m, *db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()]:
        prod = db.get(Producto, c.producto_id)
        if not prod.activo:
            raise HTTPException(400, f"{prod.nombre} está desactivado. Reactívalo antes de anular este movimiento.")
        alm = db.get(Almacen, c.almacen_id) if c.almacen_id is not None else None
        if alm and not alm.activo:
            raise HTTPException(400, f"El almacén {alm.nombre} está desactivado. Reactívalo antes de anular este movimiento.")

    producto = db.get(Producto, m.producto_id)
    stock_actual = calcular_stock(db, producto.id)
    # Lo que se deshace del mismo producto (la parte con fallas de una devolución, lo reprocesado)
    nuevo_stock = stock_actual - m.cantidad - sum(
        c.cantidad for c in db.scalars(select(Movimiento).where(
            Movimiento.origen_id == m.id, VIGENTE, Movimiento.producto_id == m.producto_id)))
    if nuevo_stock < -1e-9:
        raise HTTPException(400, f"No se puede anular: el stock de {producto.nombre} quedaría en "
                                 f"{nuevo_stock:g} {producto.unidad}, porque parte de esa entrada "
                                 "ya salió. Anula primero esas salidas.")
    # Lo que se anula no puede dejar en negativo un almacén ni un lote (también los de un traslado)
    for c in [m, *db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()]:
        if c.cantidad <= 0:
            continue
        prod = db.get(Producto, c.producto_id)
        if c.almacen_id is not None:
            en_alm = calcular_stock(db, c.producto_id, c.almacen_id)
            if en_alm - c.cantidad < -1e-9:
                alm = db.get(Almacen, c.almacen_id)
                raise HTTPException(400, f"No se puede anular: de {prod.nombre} ya salió parte de lo que entró a "
                                         f"{alm.nombre} (quedan {en_alm:g} {prod.unidad} ahí). Anula primero esas salidas.")
        if c.lote_id:
            en_lote = stock_de_lote(db, c.producto_id, c.lote_id, c.almacen_id)
            if en_lote - c.cantidad < -1e-9:
                lote = db.get(Lote, c.lote_id)
                raise HTTPException(400, f"No se puede anular: parte del lote {lote.codigo} ya salió "
                                         f"(quedan {en_lote:g} {prod.unidad}). Anula primero esas salidas.")

    # Si es una producción, se devuelven los insumos que consumió
    consumos = db.scalars(select(Movimiento).where(Movimiento.origen_id == m.id, VIGENTE)).all()
    devoluciones = []
    for c in [m, *consumos]:
        c.anulado = True
        c.anulado_por = usuario.nombre
        c.anulado_motivo = (motivo if c is m else f"se anuló la producción: {motivo}")[:200]
        c.anulado_fecha = datetime.now()
    for c in consumos:
        if c.producto_id == producto.id:
            continue
        insumo = db.get(Producto, c.producto_id)
        antes = calcular_stock(db, insumo.id)
        devoluciones.append((insumo, antes, antes - c.cantidad))
    registrar(db, usuario, "anulacion", f"Anuló {'+' if m.cantidad > 0 else '−'}{abs(m.cantidad):g} {producto.unidad} de "
                                        f"{producto.nombre} ({m.motivo}, del {m.fecha:%d/%m/%Y %H:%M}, registrado por "
                                        f"{m.usuario}). Motivo: {motivo}")
    db.commit()
    await avisar_cambio_stock(producto, stock_actual, nuevo_stock)
    for insumo, antes, despues in devoluciones:
        await avisar_cambio_stock(insumo, antes, despues)
    return {"producto": producto.nombre, "unidad": producto.unidad,
            "stock_anterior": stock_actual, "stock_actual": nuevo_stock}


@router.post("/conteo")
async def aplicar_conteo(
    datos: Conteo, db: Session = Depends(get_db),
    usuario: Usuario = Depends(solo_admin),
):
    """Ajusta el stock de cada producto contado para que coincida con lo que hay en el almacén."""
    if not datos.lineas:
        raise HTTPException(400, "No hay productos contados")
    ids = [l.producto_id for l in datos.lineas]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Hay productos repetidos en el conteo")

    bloquear_escritura(db)
    almacen = resolver_almacen(db, datos.almacen_id)
    productos = {}
    for l in datos.lineas:
        p = db.get(Producto, l.producto_id)
        if not p:
            raise HTTPException(404, "Uno de los productos ya no existe. Recarga la página.")
        if not p.activo:
            raise HTTPException(400, f"{p.nombre} está desactivado y no se puede ajustar")
        if l.contado < 0:
            raise HTTPException(400, f"La cantidad contada de {p.nombre} no puede ser negativa")
        productos[l.producto_id] = p

    # Si hubo entradas o salidas mientras se contaba, no se ajusta a ciegas
    actuales = {i: calcular_stock(db, i, almacen.id) for i in ids}
    totales = {i: calcular_stock(db, i) for i in ids}
    cambios = [
        {"producto_id": l.producto_id, "nombre": productos[l.producto_id].nombre,
         "esperado": l.esperado, "actual": actuales[l.producto_id]}
        for l in datos.lineas if abs(actuales[l.producto_id] - l.esperado) > 1e-9
    ]
    if cambios:
        raise HTTPException(409, {
            "mensaje": "Mientras contabas hubo movimientos en algunos productos. "
                       "Revisa esas cantidades y vuelve a aplicar.",
            "cambios": cambios,
        })

    nota = datos.nota.strip()
    motivo = ("ajuste por conteo físico" + (f": {nota}" if nota else ""))[:100]
    ajustes = []
    for l in datos.lineas:
        diferencia = l.contado - actuales[l.producto_id]
        if abs(diferencia) < 1e-9:
            continue
        p = productos[l.producto_id]
        # Con lotes: lo que falta se descuenta de lo que vence antes; lo que sobra queda "sin lote"
        partes = (repartir_por_lotes(db, p, -diferencia, almacen.id) if p.usa_lotes and diferencia < 0
                  else [(None, -diferencia)])
        # El primer conteo de un producto que nunca tuvo movimientos es su stock inicial, no un ajuste
        sin_movimientos = diferencia > 0 and db.scalar(select(Movimiento.id).where(
            Movimiento.producto_id == p.id, Movimiento.anulado.is_(False)).limit(1)) is None
        for lote_id, parte in partes:
            db.add(Movimiento(
                producto_id=l.producto_id, cantidad=-parte, motivo=MOTIVO_STOCK_INICIAL if sin_movimientos else motivo,
                usuario=usuario.nombre, usuario_id=usuario.id,
                costo_unitario=p.costo, lote_id=lote_id, almacen_id=almacen.id,
            ))
        ajustes.append((productos[l.producto_id], actuales[l.producto_id], l.contado, diferencia))
    detalle = "; ".join(f"{p.nombre}: {antes:g} → {ahora:g} {p.unidad}" for p, antes, ahora, _d in ajustes[:30])
    registrar(db, usuario, "conteo", f"Aplicó un conteo físico: {len(datos.lineas)} productos contados, "
                                     f"{len(ajustes)} ajustados" + (f". {detalle}" if detalle else "") +
                                     ("…" if len(ajustes) > 30 else ""))
    db.commit()

    for p, _antes, _ahora, dif in ajustes:
        await avisar_cambio_stock(p, totales[p.id], totales[p.id] + dif)
    return {
        "contados": len(datos.lineas),
        "ajustados": len(ajustes),
        "ajustes": [{"nombre": p.nombre, "unidad": p.unidad, "antes": antes, "ahora": ahora,
                     "diferencia": dif} for p, antes, ahora, dif in ajustes],
    }


@router.get("/productos/{producto_id}/detalle")
def detalle_producto(
    producto_id: int, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    movimientos = db.scalars(
        select(Movimiento).where(Movimiento.producto_id == producto_id, VIGENTE)
        .order_by(Movimiento.fecha, Movimiento.id)
    ).all()

    # Stock acumulado después de cada movimiento (últimos 200 puntos)
    serie, stock = [], 0
    for m in movimientos:
        stock += m.cantidad
        serie.append({"fecha": m.fecha.isoformat(timespec="minutes"), "stock": stock})
    return {
        "id": producto.id, "codigo": producto.codigo, "nombre": producto.nombre,
        "tipo": producto.tipo, "unidad": producto.unidad,
        "stock": stock, "stock_minimo": producto.stock_minimo,
        "estado": "nuevo" if not movimientos else estado_stock(stock, producto.stock_minimo),
        "activo": producto.activo,
        **(montos(producto, stock) if es_admin(usuario) else {}),
        "presentaciones": presentaciones_por_producto(db).get(producto.id, []),
        "usa_lotes": producto.usa_lotes,
        "lotes": lotes_con_stock(db, producto) if producto.usa_lotes else [],
        "almacenes": [{"id": a.id, "nombre": a.nombre, "stock": round(calcular_stock(db, producto.id, a.id), 6)}
                      for a in almacenes_activos(db)],
        "serie": serie[-200:],
        "ultimos": [
            {"fecha": m.fecha.strftime("%d/%m/%Y %H:%M"), "cantidad": m.cantidad,
             "motivo": m.motivo, "usuario": m.usuario,
             "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion,
             "lote": db.get(Lote, m.lote_id).codigo if m.lote_id else None}
            for m in reversed(movimientos[-5:])
        ],
    }


@router.get("/movimientos")
def listar_movimientos(
    desde: date | None = None, hasta: date | None = None, limite: int = 2000,
    db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual),
):
    """Movimientos entre dos fechas (ambas incluidas), del más reciente al más antiguo."""
    if desde and hasta and desde > hasta:
        raise HTTPException(400, "La fecha inicial no puede ser posterior a la final")
    limite = max(1, min(limite, 5000))
    consulta = (
        select(Movimiento, Producto, Proveedor.nombre)
        .join(Producto, Producto.id == Movimiento.producto_id)
        .outerjoin(Proveedor, Proveedor.id == Movimiento.proveedor_id)
        .order_by(Movimiento.fecha.desc(), Movimiento.id.desc())
    )
    if desde:
        consulta = consulta.where(Movimiento.fecha >= datetime.combine(desde, time.min))
    if hasta:
        consulta = consulta.where(Movimiento.fecha < datetime.combine(hasta + timedelta(days=1), time.min))
    # Se pide uno de más para saber si quedaron movimientos fuera del límite
    filas = db.execute(consulta.limit(limite + 1)).all()
    truncado = len(filas) > limite
    filas = filas[:limite]
    consulta_s, _stock, _estado = consulta_stock()
    stocks = {p.id: stock for p, stock, _u, _e in db.execute(consulta_s).all()}
    ids_lote = {m.lote_id for m, *_ in filas if m.lote_id}
    nombres_almacen = dict(db.execute(select(Almacen.id, Almacen.nombre)).all())
    lotes = dict(db.execute(select(Lote.id, Lote.codigo).where(Lote.id.in_(ids_lote))).all()) if ids_lote else {}
    return {"truncado": truncado, "limite": limite, "movimientos": [
        {
            "id": m.id,
            "fecha": m.fecha.strftime("%d/%m/%Y %H:%M"),
            "codigo": p.codigo,
            "producto": p.nombre,
            "cantidad": m.cantidad,
            "unidad": p.unidad,
            "motivo": m.motivo,
            "presentacion": m.presentacion,
            "cantidad_presentacion": m.cantidad_presentacion,
            "lote": lotes.get(m.lote_id),
            "lote_id": m.lote_id,
            "almacen": nombres_almacen.get(m.almacen_id),
            "proveedor": proveedor,
            "documento": m.documento or "",
            "cliente": m.cliente or "",
            # Si se anotó otro día (con fecha pasada): cuándo se anotó de verdad
            "registrado": m.registrado.strftime("%d/%m/%Y %H:%M")
                          if m.registrado and m.registrado.date() != m.fecha.date() else None,
            "usuario": m.usuario,
            "stock_producto": stocks.get(p.id, 0),
            "anulado": m.anulado,
            "anulado_por": m.anulado_por,
            "anulado_motivo": m.anulado_motivo,
            "anulado_fecha": m.anulado_fecha.strftime("%d/%m/%Y %H:%M") if m.anulado_fecha else None,
            "puede_anular": puede_anular(m, usuario),
            "origen_id": m.origen_id,
            **({"valor": numeros.dinero(abs(m.cantidad) * (m.costo_unitario if m.costo_unitario is not None else p.costo)),
                "precio_unitario": m.precio_unitario} if es_admin(usuario) else {}),
        }
        for m, p, proveedor in filas
    ]}
