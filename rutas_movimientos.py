"""Rutas — Movimientos: entradas y salidas, lotes, presentaciones, reproceso y recetas."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


@router.get("/productos/{producto_id}/lotes")
def ver_lotes(producto_id: int, almacen_id: int | None = None, db: Session = Depends(get_db),
              _: Usuario = Depends(usuario_actual)):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    sugerido = sugerir_lote(db, producto)
    vence = (date.today() + timedelta(days=producto.vida_util_dias)).isoformat() if producto.vida_util_dias else None
    todos = [{"codigo": l.codigo, "vencimiento": l.vencimiento.isoformat() if l.vencimiento else None}
             for l in db.scalars(select(Lote).where(Lote.producto_id == producto_id).order_by(Lote.creado.desc()))]
    return {"con_stock": lotes_con_stock(db, producto, almacen_id), "todos": todos[:200],
            "sugerido": sugerido, "vencimiento_sugerido": vence}


@router.get("/lotes/vencimientos")
def lotes_por_vencer(dias: int = DIAS_POR_VENCER, db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Lotes con stock que ya vencieron o vencen en los próximos días."""
    dias = max(0, min(dias, 3650))
    limite = date.today() + timedelta(days=dias)
    resultado = []
    con_lotes = db.scalars(select(Producto).where(Producto.usa_lotes, Producto.activo)).all()
    for p in con_lotes:
        for l in lotes_con_stock(db, p):
            if l["vencimiento"] and date.fromisoformat(l["vencimiento"]) <= limite:
                resultado.append({**l, "producto_id": p.id, "producto": p.nombre, "codigo_producto": p.codigo,
                                  "unidad": p.unidad, "vencido": l["dias"] < 0})
    resultado.sort(key=lambda l: (l["dias"], l["producto"]))
    return {"dias": dias, "lotes": resultado, "productos_con_lotes": len(con_lotes)}


@router.get("/lotes/{lote_id}")
def trazabilidad_lote(lote_id: int, db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual)):
    """De dónde vino un lote y a dónde fue: compra o producción (con los lotes de insumos que usó),
    ventas, y en qué producciones se usó."""
    lote = db.get(Lote, lote_id)
    if not lote:
        raise HTTPException(404, "Lote no encontrado")
    producto = db.get(Producto, lote.producto_id)
    nombre_lote = lambda i: (db.get(Lote, i).codigo if i else "sin lote")

    def resumen(m: Movimiento) -> dict:
        proveedor = db.get(Proveedor, m.proveedor_id).nombre if m.proveedor_id else None
        return {"id": m.id, "fecha": m.fecha.strftime("%d/%m/%Y %H:%M"), "cantidad": m.cantidad,
                "motivo": m.motivo, "usuario": m.usuario, "proveedor": proveedor, "anulado": m.anulado,
                "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion}

    movimientos = []
    for m in db.scalars(select(Movimiento).where(Movimiento.lote_id == lote_id).order_by(Movimiento.fecha, Movimiento.id)):
        dato = resumen(m)
        if m.cantidad > 0 and m.tipo == "produccion":
            # Producción de este lote: qué insumos (y de qué lotes) llevó
            dato["insumos"] = [
                {"producto": i.nombre, "codigo": i.codigo, "unidad": i.unidad, "cantidad": -c.cantidad,
                 "lote": nombre_lote(c.lote_id), "lote_id": c.lote_id}
                for c, i in db.execute(select(Movimiento, Producto).join(Producto, Producto.id == Movimiento.producto_id)
                                       .where(Movimiento.origen_id == m.id).order_by(Producto.nombre))]
            reproc = db.execute(select(ReprocesoInsumo, Producto).join(Producto, Producto.id == ReprocesoInsumo.insumo_id)
                                .where(ReprocesoInsumo.produccion_id == m.id).order_by(Producto.nombre)).all()
            if reproc:
                dato["materia_reprocesada"] = [
                    {"producto": i.nombre, "unidad": i.unidad, "cantidad": r.cantidad, "fiscalizado": i.fiscalizado,
                     "estimado": r.estimado} for r, i in reproc]
        origen = db.get(Movimiento, m.origen_id) if m.origen_id else None
        if origen and origen.tipo == "produccion":
            # Se usó en una producción: qué se produjo y en qué lote
            hecho = db.get(Producto, origen.producto_id)
            dato["produccion"] = {"producto": hecho.nombre, "codigo": hecho.codigo, "unidad": hecho.unidad,
                                  "cantidad": origen.cantidad, "lote": nombre_lote(origen.lote_id),
                                  "lote_id": origen.lote_id, "fecha": origen.fecha.strftime("%d/%m/%Y")}
        movimientos.append(dato)
    stock = sum(m["cantidad"] for m in movimientos if not m["anulado"])
    hoy = date.today()
    return {
        "id": lote.id, "codigo": lote.codigo, "producto_id": producto.id, "producto": producto.nombre,
        "codigo_producto": producto.codigo, "unidad": producto.unidad, "stock": round(stock, 6),
        "vencimiento": lote.vencimiento.isoformat() if lote.vencimiento else None,
        "dias": (lote.vencimiento - hoy).days if lote.vencimiento else None,
        "creado": lote.creado.strftime("%d/%m/%Y"), "movimientos": movimientos,
    }


@router.put("/productos/{producto_id}/presentaciones")
async def guardar_presentaciones(producto_id: int, datos: ListaPresentaciones, db: Session = Depends(get_db),
                                 admin: Usuario = Depends(solo_admin)):
    """Reemplaza las presentaciones del producto. Los movimientos ya registrados no cambian."""
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    actuales = {pr.id: pr for pr in db.scalars(select(Presentacion).where(Presentacion.producto_id == producto_id))}
    vistos = set()
    for d in datos.presentaciones:
        nombre = d.nombre.strip()
        if not nombre:
            raise HTTPException(400, "Cada presentación necesita un nombre (por ejemplo: Cilindro, Caja, Bidón)")
        if nombre.lower() in vistos:
            raise HTTPException(400, f"La presentación «{nombre}» está repetida")
        if nombre.lower() == producto.unidad.strip().lower():
            raise HTTPException(400, f"«{nombre}» ya es la unidad del producto: no hace falta agregarla")
        if not 0 < d.factor <= MAX_CANTIDAD:
            raise HTTPException(400, f"Indica cuántos {producto.unidad} trae un(a) {nombre} (un número mayor que cero)")
        if d.id is not None and d.id not in actuales:
            raise HTTPException(400, "Una de las presentaciones ya no existe. Recarga la página.")
        vistos.add(nombre.lower())
    conservar = {d.id for d in datos.presentaciones if d.id is not None}
    for pr_id, pr in actuales.items():
        if pr_id not in conservar:
            db.delete(pr)
    for d in datos.presentaciones:
        pr = actuales[d.id] if d.id is not None else Presentacion(producto_id=producto_id)
        pr.nombre, pr.factor = d.nombre.strip(), round(d.factor, 6)
        db.add(pr)
    lista = ", ".join(f"{d.nombre.strip()} = {d.factor:g} {producto.unidad}" for d in datos.presentaciones) or "ninguna"
    registrar(db, admin, "producto", f"Cambió las presentaciones de {producto.codigo} {producto.nombre}: {lista}")
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto_id})
    return presentaciones_por_producto(db).get(producto_id, [])


@router.post("/productos/{producto_id}/movimientos")
async def registrar_movimiento(
    producto_id: int, datos: MovimientoNuevo, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    motivo = datos.motivo.strip()
    if not motivo:
        raise HTTPException(400, "Indica el motivo del movimiento")
    if datos.cantidad == 0:
        raise HTTPException(400, "La cantidad no puede ser cero")
    # Desde aquí hasta el commit, nadie más puede cambiar stock
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not producto.activo:
        raise HTTPException(400, f"{producto.nombre} está desactivado. Reactívalo para registrar movimientos.")
    if motivo == MOTIVO_STOCK_INICIAL:
        # Lo que ya había al empezar a usar la app: una sola vez, antes de cualquier otro movimiento.
        # Después, las diferencias se corrigen con el conteo físico.
        if datos.cantidad < 0:
            raise HTTPException(400, "El stock inicial es una entrada")
        ya = db.scalar(select(Movimiento.id).where(Movimiento.producto_id == producto_id, Movimiento.anulado.is_(False)).limit(1))
        if ya is not None:
            raise HTTPException(400, f"{producto.nombre} ya tiene movimientos: el stock inicial solo se carga al empezar. "
                                     "Para corregir lo que hay, usa el conteo físico.")
    if producto.tipo == "terminado" and datos.cantidad < 0 and tipos.tipo_de_motivo(motivo) == "consumo":
        # Lo que se consume en producción son los insumos (la receta los descuenta sola)
        raise HTTPException(400, f"{producto.nombre} es un producto terminado: no se consume en producción. "
                                 "Regístralo como venta o como merma.")
    if motivo == "compra" and producto.tipo == "terminado" and datos.cantidad > 0:
        # Lo que la empresa fabrica no se compra: entra con su producción (la pantalla ni lo ofrece)
        raise HTTPException(400, f"{producto.nombre} es un producto terminado: no se compra, se registra con su producción.")
    fecha_mov = fecha_del_movimiento(datos.fecha)
    documento = " ".join((datos.documento or "").split())[:60]
    cliente = " ".join((datos.cliente or "").split())[:120]

    presentacion = None
    if datos.presentacion_id is not None:
        presentacion = db.get(Presentacion, datos.presentacion_id)
        if not presentacion or presentacion.producto_id != producto_id:
            raise HTTPException(400, "Esa presentación no es de este producto. Recarga la página.")
        cantidad_presentacion = datos.cantidad
        datos.cantidad = round(datos.cantidad * presentacion.factor, 6)
        for campo in ("defectuosas", "reproceso", "base_receta"):
            if getattr(datos, campo) is not None:
                setattr(datos, campo, round(getattr(datos, campo) * presentacion.factor, 6))
        if abs(datos.cantidad) > MAX_CANTIDAD:
            raise HTTPException(400, "La cantidad es demasiado grande")
        if datos.costo_unitario is not None:
            datos.costo_unitario = round(datos.costo_unitario / presentacion.factor, 6)
        if datos.precio_unitario is not None:
            datos.precio_unitario = round(datos.precio_unitario / presentacion.factor, 6)

    almacen = resolver_almacen(db, datos.almacen_id)
    # Merma («merma: vencido»…); «ajuste» era su nombre anterior
    if almacen.reproceso and tipos.tipo_de_motivo(motivo) not in ("merma", "ajuste"):
        raise HTTPException(400, f"{almacen.nombre} solo guarda lo devuelto con fallas: úsalo en una producción "
                                 "(reproceso) o trasládalo a otro almacén.")
    defectuosas = round(datos.defectuosas or 0, 6) if motivo == MOTIVO_DEVOLUCION and datos.cantidad > 0 else 0
    if defectuosas and defectuosas > datos.cantidad + 1e-9:
        raise HTTPException(400, "Las unidades con fallas no pueden ser más que las devueltas")
    if motivo == MOTIVO_DEVOLUCION and datos.cantidad > 0 and producto.usa_lotes:
        codigo = (datos.lote or "").strip().upper()
        if codigo and not db.scalar(select(Lote).where(Lote.producto_id == producto.id, Lote.codigo == codigo)):
            raise HTTPException(400, f"El lote {codigo} no existe: lo devuelto vuelve al lote de donde salió")
    reproceso = None
    if motivo == MOTIVO_PRODUCCION and datos.cantidad > 0 and (datos.reproceso or 0) > 1e-9:
        reproceso = preparar_reproceso(db, producto, datos)
    # Porción de una mezcla separada que se agrega: lo que trae ya se descontó al separarla
    mezcla_uso = None
    if datos.mezcla_id is not None:
        if motivo != MOTIVO_PRODUCCION or datos.cantidad <= 0:
            raise HTTPException(400, "Una mezcla separada solo se agrega en una producción")
        mezcla_uso = preparar_mezcla(db, producto, datos.mezcla_id, datos.mezcla_peso)
    if datos.consumos_reales is not None and (motivo != MOTIVO_PRODUCCION or datos.cantidad <= 0):
        raise HTTPException(400, "Las cantidades reales de insumos solo se indican en una producción")
    varios = len(almacenes_activos(db)) > 1
    stock_actual = calcular_stock(db, producto_id)
    if stock_actual + datos.cantidad < -1e-9:
        raise HTTPException(400, f"Stock insuficiente: hay {stock_actual:g} {producto.unidad} de {producto.nombre}")
    if datos.cantidad < 0:
        en_almacen = calcular_stock(db, producto_id, almacen.id)
        if en_almacen + datos.cantidad < -1e-9:
            raise HTTPException(400, f"Stock insuficiente en {almacen.nombre}: hay {en_almacen:g} {producto.unidad} de "
                                     f"{producto.nombre}. Si está en otro almacén, trasládalo primero.")
    lote = lote_del_movimiento(db, producto, datos, motivo, almacen) if producto.usa_lotes else None

    proveedor_id = None
    if motivo == "compra" and datos.cantidad > 0:
        proveedor_id = (proveedor_valido(db, datos.proveedor_id) if "proveedor_id" in datos.model_fields_set
                        else producto.proveedor_id)
    costo = producto.costo
    if datos.costo_unitario is not None and datos.cantidad > 0 and es_admin(usuario):
        costo = datos.costo_unitario
        if motivo in ("compra", MOTIVO_STOCK_INICIAL):
            producto.costo = costo   # el costo del producto pasa a ser el de la última compra (o el del stock inicial)

    # Producción con receta: se revisan todos los insumos antes de registrar nada
    consumos = []
    almacen_insumos = almacen
    # Con reproceso, la materia prima nueva es para lo producido menos lo reprocesado (o lo que se indique)
    base = datos.cantidad
    if reproceso:
        base = datos.base_receta if datos.base_receta is not None else max(datos.cantidad - reproceso["cantidad"], 0)
    reales = datos.consumos_reales is not None
    if motivo == MOTIVO_PRODUCCION and datos.cantidad > 0 and (reales or (datos.usar_receta and base > 1e-9)):
        if datos.almacen_insumos_id is not None:
            almacen_insumos = resolver_almacen(db, datos.almacen_insumos_id)
        if reales:
            # Lo que de verdad se echó en esta tanda (a veces cambian las cantidades de la receta)
            consumos = consumos_indicados(db, producto, datos.consumos_reales, almacen_insumos.id)
        else:
            consumos = consumos_de_produccion(db, producto, base, almacen_insumos.id)
            if mezcla_uso:
                # Lo que ya trae la mezcla no se vuelve a echar ni a descontar
                consumos = [(i, round(max(c - mezcla_uso["contenido"].get(i.id, 0), 0), 4), s) for i, c, s in consumos]
                consumos = [x for x in consumos if x[1] > 0]
        faltan = [f"{i.nombre} (necesitas {c:g} {i.unidad}, hay {s:g})" for i, c, s in consumos if s < c - 1e-9]
        if faltan:
            raise HTTPException(400, "No alcanzan los insumos" + (f" en {almacen_insumos.nombre}" if varios else "") +
                                     ": " + "; ".join(faltan))
        # Con la receta exacta (no con los consumos redondeados): así no depende del tamaño de la producción
        lineas = db.scalars(select(RecetaInsumo).where(RecetaInsumo.producto_id == producto.id)).all()
        costo_receta = sum(l.cantidad * db.get(Producto, l.insumo_id).costo for l in lineas) / (producto.rinde or 1)
        if reproceso and costo_receta > 0:
            # Lo reprocesado entra con el costo que ya tenía: el costo es el promedio de las dos partes
            costo_receta = (costo_receta * base + producto.costo * reproceso["cantidad"]) / datos.cantidad
        if reales or mezcla_uso:
            # Con lo que de verdad lleva: insumos nuevos + lo que trae la mezcla + lo reprocesado
            total = sum(c * i.costo for i, c, _s in consumos)
            if mezcla_uso:
                total += sum(c * db.get(Producto, i).costo for i, c in mezcla_uso["contenido"].items())
            if reproceso:
                total += producto.costo * reproceso["cantidad"]
            costo_receta = total / datos.cantidad
        if costo_receta > 0:
            costo = numeros.costo(costo_receta)
            producto.costo = costo   # el costo del producto terminado es el de su última producción

    # Devolución con fallas: las buenas entran al almacén elegido y las con fallas al de reproceso,
    # en dos movimientos unidos (anular la devolución deshace las dos partes)
    buenas = round(datos.cantidad - defectuosas, 6)
    alm_fallas = almacen_reproceso(db) if defectuosas > 1e-9 else None
    if defectuosas > 1e-9 and buenas <= 1e-9:
        almacen, buenas = alm_fallas, defectuosas   # todo vino con fallas: un solo movimiento
        defectuosas = 0
        alm_fallas = None
        varios = True
    proporcion = buenas / datos.cantidad if presentacion else 1
    # Precio de esta venta: el que anote el administrador (descuento, otro precio) o el del producto
    precio = None
    if motivo == "venta":
        precio = datos.precio_unitario if datos.precio_unitario is not None and es_admin(usuario) else producto.precio
    movimiento = Movimiento(
        producto_id=producto_id, cantidad=buenas,
        motivo=motivo, usuario=usuario.nombre, usuario_id=usuario.id,
        costo_unitario=costo, precio_unitario=precio,
        proveedor_id=proveedor_id, fecha=fecha_mov, documento=documento, cliente=cliente,
        presentacion=texto_presentacion(presentacion, producto) if presentacion else None,
        cantidad_presentacion=round(abs(cantidad_presentacion) * proporcion, 6) if presentacion else None,
        lote_id=lote.id if lote else None,
        almacen_id=almacen.id,
    )
    db.add(movimiento)
    db.flush()   # para tener el id de la producción
    if alm_fallas:
        db.add(Movimiento(
            producto_id=producto_id, cantidad=defectuosas, motivo=f"{MOTIVO_DEVOLUCION} con fallas (para reproceso)",
            usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=costo,
            fecha=fecha_mov, documento=documento, cliente=cliente,
            presentacion=movimiento.presentacion,
            cantidad_presentacion=round(abs(cantidad_presentacion) - movimiento.cantidad_presentacion, 6) if presentacion else None,
            lote_id=lote.id if lote else None, almacen_id=alm_fallas.id, origen_id=movimiento.id))
    if reproceso:
        registrar_reproceso(db, producto, movimiento, reproceso, usuario)
    if mezcla_uso:
        db.add(MezclaUso(mezcla_id=mezcla_uso["mezcla"].id, peso=mezcla_uso["peso"], produccion_id=movimiento.id,
                         usuario=usuario.nombre, fecha=fecha_mov))
        # Lo que traía la porción, como lo reprocesado: ya se descontó, no es un consumo nuevo
        for insumo_id, c in mezcla_uso["contenido"].items():
            if c > 1e-9:
                db.add(ReprocesoInsumo(produccion_id=movimiento.id, insumo_id=insumo_id, cantidad=round(c, 6)))
    totales_insumos = {i.id: calcular_stock(db, i.id) for i, _c, _s in consumos}
    for insumo, cantidad, _stock in consumos:
        # Insumos con lotes: se descuenta primero de lo que vence antes (puede tocar varios lotes)
        partes = (repartir_por_lotes(db, insumo, cantidad, almacen_insumos.id) if insumo.usa_lotes
                  else [(None, cantidad)])
        for lote_id, parte in partes:
            db.add(Movimiento(
                producto_id=insumo.id, cantidad=-parte,
                motivo=f"consumo en producción: {datos.cantidad:g} {producto.nombre}"[:100],
                usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=insumo.costo,
                origen_id=movimiento.id, lote_id=lote_id, almacen_id=almacen_insumos.id,
                fecha=fecha_mov, documento=documento,
            ))
    db.commit()

    nuevo_stock = calcular_stock(db, producto_id)
    await avisar_cambio_stock(producto, stock_actual, nuevo_stock)
    for insumo, cantidad, _stock in consumos:
        await avisar_cambio_stock(insumo, totales_insumos[insumo.id], totales_insumos[insumo.id] - cantidad)
    respuesta = {
        "producto": producto.nombre,
        "stock_anterior": stock_actual,
        "stock_actual": nuevo_stock,
        "lote": lote.codigo if lote else None,
        "almacen": almacen.nombre if varios else None,
        "consumos": [{"nombre": i.nombre, "cantidad": c, "unidad": i.unidad} for i, c, _s in consumos],
    }
    if alm_fallas:
        respuesta["con_fallas"] = {"cantidad": defectuosas, "almacen": alm_fallas.nombre}
    if mezcla_uso:
        respuesta["mezcla"] = {"codigo": mezcla_uso["mezcla"].codigo, "peso": mezcla_uso["peso"], "queda": mezcla_uso["queda"]}
    if reproceso:
        respuesta["reproceso"] = {
            "cantidad": reproceso["cantidad"], "almacen": reproceso["almacen"].nombre,
            "contenido": [{"nombre": i.nombre, "cantidad": round(c, 4), "unidad": i.unidad}
                          for i, c in reproceso["contenido"].items()]}
    return respuesta


@router.get("/productos/{producto_id}/reproceso")
def ver_reproceso(producto_id: int, cantidad: float = 0, lote_id: int | None = None,
                  db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Para el formulario de producción: cuánto hay para reprocesar (por lote) y qué materia prima trae."""
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    alm = almacen_reproceso(db, crear=False)
    if not alm or not alm.activo:
        return {"almacen": None, "stock": 0, "lotes": [], "contenido": [], "estimado": False}
    lotes = lotes_con_stock(db, producto, alm.id) if producto.usa_lotes else []
    cantidad = max(0.0, min(cantidad, MAX_CANTIDAD))
    if producto.usa_lotes and lote_id is None:
        partes = repartir_por_lotes(db, producto, cantidad, alm.id) if cantidad else []
    else:
        partes = [(lote_id or None, cantidad)] if cantidad else []
    contenido: dict[int, float] = {}
    estimado = False
    for lid, parte in partes:
        por_unidad, est = contenido_por_unidad(db, producto, lid)
        estimado |= est
        for i, c in por_unidad.items():
            contenido[i] = contenido.get(i, 0) + c * parte
    return {"almacen": alm.nombre, "almacen_id": alm.id, "stock": calcular_stock(db, producto.id, alm.id),
            "lotes": lotes, "estimado": estimado,
            "contenido": [{"insumo_id": i, "nombre": db.get(Producto, i).nombre, "unidad": db.get(Producto, i).unidad,
                           "fiscalizado": db.get(Producto, i).fiscalizado, "cantidad": round(c, 6)}
                          for i, c in sorted(contenido.items(), key=lambda x: db.get(Producto, x[0]).nombre)]}


# ---------- Recetas ----------
@router.get("/productos/{producto_id}/receta")
def ver_receta(producto_id: int, almacen_id: int | None = None, db: Session = Depends(get_db),
               usuario: Usuario = Depends(usuario_actual)):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    lineas = db.execute(
        select(RecetaInsumo, Producto).join(Producto, Producto.id == RecetaInsumo.insumo_id)
        .where(RecetaInsumo.producto_id == producto_id).order_by(Producto.nombre)
    ).all()
    insumos = [
        {"insumo_id": i.id, "codigo": i.codigo, "nombre": i.nombre, "unidad": i.unidad,
         "cantidad": l.cantidad, "stock": calcular_stock(db, i.id, almacen_id), "activo": i.activo,
         "fiscalizado": i.fiscalizado,
         **({"costo": i.costo, "subtotal": numeros.dinero(l.cantidad * i.costo)} if es_admin(usuario) else {})}
        for l, i in lineas
    ]
    respuesta = {"producto_id": producto.id, "nombre": producto.nombre, "unidad": producto.unidad,
                 "rinde": producto.rinde, "insumos": insumos}
    if es_admin(usuario):
        costo_tanda = sum(l.cantidad * i.costo for l, i in lineas)
        respuesta |= {"costo_tanda": numeros.dinero(costo_tanda),
                      "costo_unidad": numeros.costo(costo_tanda / (producto.rinde or 1))}
    return respuesta


@router.put("/productos/{producto_id}/receta")
def guardar_receta(
    producto_id: int, datos: RecetaNueva, db: Session = Depends(get_db),
    usuario: Usuario = Depends(solo_admin),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if datos.rinde <= 0:
        raise HTTPException(400, "Indica cuántas unidades rinde una tanda")
    ids = [l.insumo_id for l in datos.insumos]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Hay insumos repetidos en la receta")
    for l in datos.insumos:
        insumo = db.get(Producto, l.insumo_id)
        if not insumo:
            raise HTTPException(400, "Uno de los insumos no existe")
        if insumo.id == producto_id:
            raise HTTPException(400, "Un producto no puede ser insumo de sí mismo")
        if not insumo.activo:
            raise HTTPException(400, f"{insumo.nombre} está desactivado")
        if l.cantidad <= 0:
            raise HTTPException(400, f"Indica cuánto {insumo.nombre} lleva una tanda")
    db.execute(delete(RecetaInsumo).where(RecetaInsumo.producto_id == producto_id))
    db.add_all(RecetaInsumo(producto_id=producto_id, insumo_id=l.insumo_id, cantidad=l.cantidad)
               for l in datos.insumos)
    producto.rinde = datos.rinde
    if not producto.costo and ids:
        # Todavía sin costo (no se produjo nunca): se toma el de la receta, así el valor del inventario
        # no sale en cero. Con la primera producción se calcula con lo que de verdad se gastó.
        costos = {i.id: i.costo for i in db.scalars(select(Producto).where(Producto.id.in_(ids)))}
        producto.costo = round(sum(l.cantidad * (costos.get(l.insumo_id) or 0) for l in datos.insumos) / datos.rinde, 6)
    nombres = {i.id: i.nombre for i in db.scalars(select(Producto).where(Producto.id.in_(ids)))} if ids else {}
    detalle = ", ".join(f"{l.cantidad:g} {nombres.get(l.insumo_id, '?')}" for l in datos.insumos) or "sin insumos"
    registrar(db, usuario, "producto", f"Cambió la receta de {producto.codigo} {producto.nombre} "
                                       f"(rinde {datos.rinde:g} {producto.unidad} por tanda): {detalle}")
    db.commit()
    return ver_receta(producto_id, db=db, usuario=usuario)
