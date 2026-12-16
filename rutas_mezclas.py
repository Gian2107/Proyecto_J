"""Rutas — Mezclas separadas: una tanda que no se terminó (se secó antes de echar todos los insumos) y se
guarda con su propio código (MZ-0001) para agregarla por porciones a otras producciones.

Los insumos que alcanzaron a echarse se descuentan el día de la mezcla, una sola vez. Cada porción que se
agrega después lleva su parte de esos insumos (por peso) y la producción pide menos insumo nuevo."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


def nuevo_codigo_mezcla(db: Session) -> str:
    n = (db.scalar(select(func.max(Mezcla.id))) or 0) + 1
    while db.scalar(select(Mezcla.id).where(Mezcla.codigo == f"MZ-{n:04d}")):
        n += 1
    return f"MZ-{n:04d}"


@router.get("/mezclas")
def todas_las_mezclas(todas: bool = False, db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Las mezclas separadas de todos los productos (la sección del Inventario): por defecto las que tienen algo."""
    lista = [mezcla_a_dict(db, m) for m in db.scalars(select(Mezcla).order_by(Mezcla.id.desc()).limit(300))]
    return [m for m in lista if m["vigente"] and (todas or m["restante"] > 1e-9)]


@router.get("/mezclas/{mezcla_id}")
def ver_mezcla(mezcla_id: int, db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    mezcla = db.get(Mezcla, mezcla_id)
    if not mezcla:
        raise HTTPException(404, "Mezcla no encontrada")
    return mezcla_a_dict(db, mezcla)


@router.get("/productos/{producto_id}/mezclas")
def listar_mezclas(producto_id: int, todas: bool = False, db: Session = Depends(get_db),
                   _: Usuario = Depends(usuario_actual)):
    """Las mezclas separadas de un producto: por defecto solo las que todavía tienen algo para usar."""
    if not db.get(Producto, producto_id):
        raise HTTPException(404, "Producto no encontrado")
    lista = [mezcla_a_dict(db, m) for m in db.scalars(
        select(Mezcla).where(Mezcla.producto_id == producto_id).order_by(Mezcla.id.desc()).limit(200))]
    return [m for m in lista if todas or (m["vigente"] and m["restante"] > 1e-9)]


@router.post("/productos/{producto_id}/mezclas")
async def registrar_mezcla(producto_id: int, datos: MezclaNueva, db: Session = Depends(get_db),
                           usuario: Usuario = Depends(usuario_actual)):
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not producto.activo:
        raise HTTPException(400, f"{producto.nombre} está desactivado")
    almacen = resolver_almacen(db, datos.almacen_insumos_id)
    if almacen.reproceso:
        raise HTTPException(400, f"Los insumos no salen de {almacen.nombre}: elige el almacén donde están")
    consumos = consumos_indicados(db, producto, datos.insumos, almacen.id)
    if not consumos:
        raise HTTPException(400, "Indica cuánto se echó de por lo menos un insumo")
    varios = len(almacenes_activos(db)) > 1
    faltan = [f"{i.nombre} (se echaron {c:g} {i.unidad}, hay {s:g})" for i, c, s in consumos if s < c - 1e-9]
    if faltan:
        raise HTTPException(400, "No alcanzan los insumos" + (f" en {almacen.nombre}" if varios else "") +
                                 ": " + "; ".join(faltan))
    fecha = fecha_del_movimiento(datos.fecha)
    codigo = nuevo_codigo_mezcla(db)
    peso = round(datos.peso, 6)
    # El movimiento que agrupa la mezcla: cantidad 0 (no cambia el stock del producto), con sus consumos
    origen = Movimiento(producto_id=producto.id, cantidad=0, motivo=f"mezcla separada {codigo} ({peso:g} kg)",
                        usuario=usuario.nombre, usuario_id=usuario.id, fecha=fecha, almacen_id=almacen.id,
                        costo_unitario=0)
    db.add(origen)
    db.flush()
    antes = {i.id: calcular_stock(db, i.id) for i, _c, _s in consumos}
    for insumo, cantidad, _stock in consumos:
        partes = repartir_por_lotes(db, insumo, cantidad, almacen.id) if insumo.usa_lotes else [(None, cantidad)]
        for lote_id, parte in partes:
            db.add(Movimiento(
                producto_id=insumo.id, cantidad=-parte,
                motivo=f"consumo en producción: mezcla separada {codigo} de {producto.nombre}"[:100],
                usuario=usuario.nombre, usuario_id=usuario.id, costo_unitario=insumo.costo,
                origen_id=origen.id, lote_id=lote_id, almacen_id=almacen.id, fecha=fecha))
    mezcla = Mezcla(codigo=codigo, producto_id=producto.id, peso=peso, origen_id=origen.id, fecha=fecha,
                    usuario=usuario.nombre, nota=" ".join(datos.nota.split())[:200])
    db.add(mezcla)
    db.commit()
    for insumo, cantidad, _stock in consumos:
        await avisar_cambio_stock(insumo, antes[insumo.id], antes[insumo.id] - cantidad)
    return {**mezcla_a_dict(db, mezcla),
            "consumos": [{"nombre": i.nombre, "cantidad": c, "unidad": i.unidad} for i, c, _s in consumos]}


@router.post("/mezclas/{mezcla_id}/baja")
async def dar_de_baja_mezcla(mezcla_id: int, datos: BajaMezcla, db: Session = Depends(get_db),
                             usuario: Usuario = Depends(usuario_actual)):
    """Lo que ya no sirve de una mezcla separada (se endureció, se contaminó…). Los insumos ya estaban
    descontados: queda anotado cuánto se perdió y por qué."""
    bloquear_escritura(db)
    mezcla = db.get(Mezcla, mezcla_id)
    if not mezcla or not mezcla_vigente(db, mezcla):
        raise HTTPException(404, "Mezcla no encontrada")
    motivo = " ".join(datos.motivo.split())
    if len(motivo) < 3:
        raise HTTPException(400, "Escribe por qué se da de baja")
    queda = round(mezcla.peso - usado_de_mezcla(db, mezcla.id), 6)
    peso = round(datos.peso, 6)
    if peso > queda + 1e-9:
        raise HTTPException(400, f"De la mezcla {mezcla.codigo} solo quedan {queda:g} kg")
    db.add(MezclaUso(mezcla_id=mezcla.id, peso=peso, motivo=motivo[:200], usuario=usuario.nombre))
    producto = db.get(Producto, mezcla.producto_id)
    registrar(db, usuario, "mezcla", f"Dio de baja {peso:g} kg de la mezcla separada {mezcla.codigo} de "
                                     f"{producto.nombre}. Motivo: {motivo}")
    db.commit()
    return mezcla_a_dict(db, mezcla)
