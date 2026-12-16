"""Rutas — Reportes: stock bajo, fiscalizados, resumen y primeros pasos."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


# ---------- Reportes ----------
@router.get("/reportes/stock-bajo")
def reporte_stock_bajo(
    tipo: str | None = None, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    consulta, stock, estado = consulta_stock()
    consulta = consulta.where(estado.in_(ALARMAS), Producto.activo.is_(True))
    if tipo:
        consulta = consulta.where(Producto.tipo == tipo)
    # Primero los agotados, luego los que están más lejos de su mínimo
    consulta = consulta.order_by(
        case((estado == "agotado", 0), else_=1),
        (stock - Producto.stock_minimo),
        Producto.codigo,
    )
    filas = db.execute(consulta).all()
    productos = [
        {
            "id": p.id,
            "codigo": p.codigo,
            "nombre": p.nombre,
            "tipo": p.tipo,
            "unidad": p.unidad,
            "stock": stock_p,
            "stock_minimo": p.stock_minimo,
            "faltante": max(p.stock_minimo - stock_p, 0),
            "estado": estado_p,
            "ultimo_movimiento": ultimo.strftime("%d/%m/%Y %H:%M") if ultimo else None,
            **({"costo": p.costo, "costo_reponer": numeros.dinero(max(p.stock_minimo - stock_p, 0) * p.costo)}
               if es_admin(usuario) else {}),
        }
        for p, stock_p, ultimo, estado_p in filas
    ]
    respuesta = {
        "agotados": sum(1 for x in productos if x["estado"] == "agotado"),
        "bajos": sum(1 for x in productos if x["estado"] == "bajo"),
        "productos": productos,
    }
    if es_admin(usuario):
        respuesta["costo_reponer"] = numeros.dinero(sum(x["costo_reponer"] for x in productos))
    return respuesta


@router.get("/fiscalizados")
def pagina_fiscalizados(request: Request, db: Session = Depends(get_db)):
    if not usuario_desde_token(db, request.cookies.get(COOKIE)):
        return RedirectResponse("/login")
    return pagina("fiscalizados.html")


@router.get("/reportes/fiscalizados")
def reporte_fiscalizados(desde: date | None = None, hasta: date | None = None, db: Session = Depends(get_db),
                         _: Usuario = Depends(usuario_actual)):
    """Insumos fiscalizados en un período: stock inicial, compras, consumo real en producción, otras
    entradas y salidas, stock final, y la materia prima que volvió dentro de lo reprocesado.

    Lo reprocesado ya se descontó cuando se fabricó el lote original: se muestra aparte y no se
    suma al consumo, así no se cuenta dos veces."""
    hoy = date.today()
    desde = desde or hoy.replace(day=1)
    hasta = hasta or hoy
    if hasta < desde:
        raise HTTPException(400, "La fecha final es anterior a la inicial")
    if (hasta - desde).days > 3660:
        raise HTTPException(400, "Elige un período de hasta 10 años")
    ini = datetime.combine(desde, datetime.min.time())
    fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time())
    insumos = db.scalars(select(Producto).where(Producto.fiscalizado).order_by(Producto.nombre)).all()
    ids = [p.id for p in insumos]
    es_consumo = Movimiento.origen_id.is_not(None) & (Movimiento.tipo == "consumo")

    def sumar(*condiciones):
        return dict(db.execute(select(Movimiento.producto_id, func.sum(Movimiento.cantidad))
                               .where(Movimiento.producto_id.in_(ids), VIGENTE, *condiciones)
                               .group_by(Movimiento.producto_id)).all())

    en_periodo = (Movimiento.fecha >= ini, Movimiento.fecha < fin)
    # El «stock inicial» que se cargó al empezar a usar la app es stock inicial, aunque se haya cargado en este período
    inicial = sumar(or_(Movimiento.fecha < ini, and_(*en_periodo, Movimiento.tipo == "inicial")))
    final = sumar(Movimiento.fecha < fin)
    compras = sumar(*en_periodo, Movimiento.tipo == "compra", Movimiento.cantidad > 0)
    consumo = sumar(*en_periodo, es_consumo)
    otras_entradas = sumar(*en_periodo, NO_TRASLADO, Movimiento.cantidad > 0,
                           Movimiento.tipo.not_in(("compra", "inicial")))
    otras_salidas = sumar(*en_periodo, NO_TRASLADO, Movimiento.cantidad < 0, ~es_consumo)

    produccion = aliased(Movimiento)
    reprocesado = dict(db.execute(
        select(ReprocesoInsumo.insumo_id, func.sum(ReprocesoInsumo.cantidad))
        .join(produccion, produccion.id == ReprocesoInsumo.produccion_id)
        .where(ReprocesoInsumo.insumo_id.in_(ids), produccion.anulado.is_(False),
               produccion.fecha >= ini, produccion.fecha < fin)
        .group_by(ReprocesoInsumo.insumo_id)).all())

    # Detalle por producción: cuánto de cada fiscalizado fue nuevo y cuánto venía en lo reprocesado
    detalle: dict[int, dict] = {}
    for c in db.scalars(select(Movimiento).where(Movimiento.producto_id.in_(ids), VIGENTE, es_consumo, *en_periodo)):
        detalle.setdefault(c.origen_id, {}).setdefault(c.producto_id, [0.0, 0.0])[0] -= c.cantidad
    for r, p in db.execute(select(ReprocesoInsumo, produccion).join(produccion, produccion.id == ReprocesoInsumo.produccion_id)
                           .where(ReprocesoInsumo.insumo_id.in_(ids), produccion.anulado.is_(False),
                                  produccion.fecha >= ini, produccion.fecha < fin)):
        detalle.setdefault(p.id, {}).setdefault(r.insumo_id, [0.0, 0.0])[1] += r.cantidad
    producciones = []
    for pid, por_insumo in detalle.items():
        m = db.get(Movimiento, pid)
        hecho = db.get(Producto, m.producto_id)
        reproc = -sum(c.cantidad for c in db.scalars(select(Movimiento).where(
            Movimiento.origen_id == m.id, VIGENTE, Movimiento.producto_id == m.producto_id)))
        producciones.append({
            "id": m.id, "fecha": m.fecha.strftime("%d/%m/%Y"), "orden": m.fecha.isoformat(),
            "producto": hecho.nombre, "unidad": hecho.unidad, "cantidad": m.cantidad, "reprocesado": reproc,
            "presentacion": m.presentacion, "cantidad_presentacion": m.cantidad_presentacion,
            "lote": db.get(Lote, m.lote_id).codigo if m.lote_id else None, "lote_id": m.lote_id,
            # Una mezcla separada: tanda sin terminar; sus insumos se usan aquí y llegan por porciones a otros lotes
            "mezcla": m.motivo.removeprefix("mezcla separada ") if m.tipo == "mezcla" else None,
            "insumos": {str(i): {"nuevo": round(v[0], 6), "reprocesado": round(v[1], 6)} for i, v in por_insumo.items()}})
    producciones.sort(key=lambda x: x["orden"])
    r6 = lambda d, i, signo=1: round(signo * (d.get(i) or 0), 6)
    return {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "insumos": [{"id": p.id, "codigo": p.codigo, "nombre": p.nombre, "unidad": p.unidad, "activo": p.activo,
                     "stock_inicial": r6(inicial, p.id), "compras": r6(compras, p.id), "consumo": r6(consumo, p.id, -1),
                     "otras_entradas": r6(otras_entradas, p.id), "otras_salidas": r6(otras_salidas, p.id, -1),
                     "stock_final": r6(final, p.id), "reprocesado": r6(reprocesado, p.id)} for p in insumos],
        "producciones": producciones,
    }


@router.get("/reportes/resumen")
def reporte_resumen(
    dias: int = 14, db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_actual),
):
    dias = max(1, min(dias, 90))
    hoy = datetime.now().date()
    desde = hoy - timedelta(days=dias - 1)
    es_entrada = case((Movimiento.cantidad > 0, 1), else_=0)
    es_salida = case((Movimiento.cantidad < 0, 1), else_=0)

    # Cantidad de movimientos por día (no se suman cantidades: cada producto tiene su unidad).
    # Solo los que registró una persona: los insumos que descuenta sola una producción (u otro movimiento
    # que nace de uno principal) no se cuentan aparte, o «una producción» parecería cinco movimientos.
    dia = func.date(Movimiento.fecha)
    filas = db.execute(
        select(dia, func.sum(es_entrada), func.sum(es_salida))
        .where(Movimiento.fecha >= datetime.combine(desde, datetime.min.time()), VIGENTE, NO_TRASLADO,
               Movimiento.origen_id.is_(None))
        .group_by(dia)
    ).all()
    conteo = {f: (e or 0, s or 0) for f, e, s in filas}
    por_dia = []
    for i in range(dias):
        d = desde + timedelta(days=i)
        e, s_ = conteo.get(d.isoformat(), (0, 0))
        por_dia.append({"fecha": d.isoformat(), "entradas": e, "salidas": s_})

    # Productos con más movimientos en los últimos 30 días
    hace_30 = datetime.now() - timedelta(days=30)
    activos = db.execute(
        select(Producto.codigo, Producto.nombre, func.count(Movimiento.id).label("n"),
               func.sum(es_entrada), func.sum(es_salida))
        .join(Movimiento, Movimiento.producto_id == Producto.id)
        .where(Movimiento.fecha >= hace_30, VIGENTE, NO_TRASLADO)
        .group_by(Producto.id)
        .order_by(func.count(Movimiento.id).desc())
        .limit(5)
    ).all()

    _consulta, _stock, estado = consulta_stock()
    reponer = db.scalar(
        select(func.count()).select_from(
            _consulta.where(estado.in_(ALARMAS), Producto.activo.is_(True)).subquery())
    )
    total_productos = db.scalar(select(func.count(Producto.id)).where(Producto.activo.is_(True)))
    ultimos_7 = por_dia[-7:]
    respuesta = {
        "por_dia": por_dia,
        "hoy": {"entradas": por_dia[-1]["entradas"], "salidas": por_dia[-1]["salidas"]},
        "semana": {"entradas": sum(d["entradas"] for d in ultimos_7),
                   "salidas": sum(d["salidas"] for d in ultimos_7)},
        "reponer": reponer,
        "total_productos": total_productos,
        "activos": [
            {"codigo": c, "nombre": n, "movimientos": total, "entradas": e, "salidas": s_}
            for c, n, total, e, s_ in activos
        ],
    }
    if es_admin(usuario):
        respuesta["dinero"] = resumen_dinero(db, desde)
    return respuesta


@router.get("/primeros-pasos")
def primeros_pasos(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """Lo que falta para dejar el inventario listo (lo muestra el resumen a quien recién empieza)."""
    return {
        "productos": db.scalar(select(func.count(Producto.id)).where(Producto.activo.is_(True))) > 0,
        "stock": db.scalar(select(Movimiento.id).where(VIGENTE).limit(1)) is not None,
        "equipo": db.scalar(select(func.count(Usuario.id)).where(Usuario.activo.is_(True))) > 1,
        "correo": bool(correo.leer().get("activo")),
    }
