"""Rutas — Productos: crear, editar, listar, activar e importar/exportar con Excel."""
from fastapi import APIRouter

from nucleo import *  # noqa: F401,F403  (ayudas, modelos, dependencias y librerías comunes)

router = APIRouter()


# ---------- Productos y movimientos ----------
@router.post("/productos")
async def crear_producto(
    datos: ProductoNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    limpio = limpiar_producto(datos)
    existe = db.scalar(select(Producto).where(Producto.codigo == limpio["codigo"]))
    if existe:
        extra = " (está desactivado; puedes reactivarlo)" if not existe.activo else ""
        raise HTTPException(400, f"El código {limpio['codigo']} ya lo usa {existe.nombre}{extra}")
    if "proveedor_id" in datos.model_fields_set:
        limpio["proveedor_id"] = proveedor_valido(db, datos.proveedor_id)
    if "categoria" in limpio:
        limpio["categoria"] = unificar_categoria(db, limpio["categoria"])
    producto = Producto(**limpio)
    db.add(producto)
    registrar(db, admin, "producto", f"Creó el producto {producto.codigo} {producto.nombre}")
    db.commit()
    db.refresh(producto)
    await gestor.avisar({"evento": "producto_nuevo", "producto_id": producto.id})
    return {"id": producto.id, "codigo": producto.codigo,
            "nombre": producto.nombre, "stock": 0}


@router.put("/productos/{producto_id}")
async def editar_producto(
    producto_id: int, datos: ProductoNuevo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    limpio = limpiar_producto(datos)
    otro = db.scalar(select(Producto).where(
        Producto.codigo == limpio["codigo"], Producto.id != producto_id))
    if otro:
        raise HTTPException(400, f"El código {limpio['codigo']} ya lo usa {otro.nombre}")
    if "proveedor_id" in datos.model_fields_set:
        limpio["proveedor_id"] = proveedor_valido(db, datos.proveedor_id)
    if "categoria" in limpio:
        limpio["categoria"] = unificar_categoria(db, limpio["categoria"])
    if producto.usa_lotes and limpio.get("usa_lotes") is False:
        con_stock = [l for l in lotes_con_stock(db, producto) if l["id"]]
        if con_stock:
            raise HTTPException(400, f"No se pueden quitar los lotes: todavía hay stock en {len(con_stock)} "
                                     f"{'lote' if len(con_stock) == 1 else 'lotes'}. Sácalo o ajústalo primero.")
    antes = datos_para_registro(db, producto)
    for campo, valor in limpio.items():
        setattr(producto, campo, valor)
    db.flush()
    cambios = diferencias(antes, datos_para_registro(db, producto), CAMPOS_PRODUCTO)
    if cambios:
        registrar(db, admin, "producto", f"Editó {producto.codigo} {producto.nombre}. " + "; ".join(cambios))
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto.id})
    return {"id": producto.id, **limpio}


@router.post("/productos/importar")
async def importar_productos(datos: ArchivoImportar, db: Session = Depends(get_db),
                             usuario: Usuario = Depends(solo_admin)):
    texto = datos.archivo.split(",", 1)[1] if datos.archivo[:100].count(",") else datos.archivo
    try:
        contenido = base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "No se pudo leer el archivo")
    if len(contenido) > MAX_ARCHIVO:
        raise HTTPException(400, "El archivo pesa más de 5 MB")
    try:
        filas = excel.leer_tabla(contenido, datos.nombre, "Productos")
    except excel.ArchivoInvalido as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "No se pudo leer el archivo. Ábrelo en Excel, guárdalo como .xlsx y vuelve a intentarlo.")
    if datos.confirmar:
        bloquear_escritura(db)   # nadie más cambia productos mientras se importa
    analisis = analizar_importacion(db, filas)
    cuenta = analisis["cuenta"]
    if datos.confirmar:
        if cuenta["error"]:
            raise HTTPException(400, f"Hay {cuenta['error']} {'fila' if cuenta['error'] == 1 else 'filas'} con errores. "
                                     "Corrígelas en el Excel y vuelve a subirlo.")
        if not cuenta["nuevo"] and not cuenta["actualizar"]:
            raise HTTPException(400, "No hay nada que importar: todo está igual que en la app.")
        aplicar_importacion(db, analisis, usuario)
        registrar(db, usuario, "producto", f"Importó desde {datos.nombre[:80]}: {cuenta['nuevo']} productos nuevos y "
                                           f"{cuenta['actualizar']} actualizados" +
                  (f"; proveedores nuevos: {', '.join(analisis['proveedores_nuevos'])}" if analisis["proveedores_nuevos"] else ""))
        db.commit()
        await gestor.avisar({"evento": "productos_importados"})
    for fila in analisis["filas"]:
        del fila["valores"]
    return {**analisis, "guardado": datos.confirmar}


@router.get("/productos/plantilla")
def plantilla_productos(_: Usuario = Depends(solo_admin)):
    return respuesta_excel(excel.escribir_xlsx(hojas_excel([])), "plantilla-productos.xlsx")


@router.get("/productos/excel")
def exportar_productos(db: Session = Depends(get_db), _: Usuario = Depends(solo_admin)):
    """Los productos activos en el mismo formato de la plantilla: se pueden corregir y volver a subir."""
    proveedores = {p.id: p.nombre for p in db.scalars(select(Proveedor))}
    consulta, _, _ = consulta_stock()
    filas = [[p.codigo, p.nombre, NOMBRE_TIPO.get(p.tipo, p.tipo), p.unidad, p.stock_minimo, stock,
              p.costo, p.precio, proveedores.get(p.proveedor_id, ""), p.categoria]
             for p, stock, _, _ in db.execute(consulta.where(Producto.activo).order_by(Producto.codigo)).all()]
    return respuesta_excel(excel.escribir_xlsx(hojas_excel(filas)), f"productos-{date.today():%Y-%m-%d}.xlsx")


@router.post("/productos/{producto_id}/activo")
async def cambiar_activo(
    producto_id: int, datos: EstadoActivo, db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    bloquear_escritura(db)
    producto = db.get(Producto, producto_id)
    if not producto:
        raise HTTPException(404, "Producto no encontrado")
    if not datos.activo:
        stock = calcular_stock(db, producto_id)
        if stock > 0:
            raise HTTPException(400, f"Todavía hay {stock:g} {producto.unidad} de {producto.nombre}. "
                                     "Registra la salida (o una merma) hasta dejarlo en 0 antes de desactivarlo.")
    if producto.activo != datos.activo:
        registrar(db, admin, "producto", f"{'Reactivó' if datos.activo else 'Desactivó'} {producto.codigo} {producto.nombre}")
    producto.activo = datos.activo
    db.commit()
    await gestor.avisar({"evento": "producto_editado", "producto_id": producto.id})
    return {"id": producto.id, "activo": producto.activo}


@router.get("/categorias")
def listar_categorias(db: Session = Depends(get_db), _: Usuario = Depends(usuario_actual)):
    """Las categorías en uso (de productos activos), con cuántos productos tiene cada una."""
    filas = db.execute(select(Producto.categoria, func.count()).where(Producto.activo, Producto.categoria != "")
                       .group_by(Producto.categoria).order_by(func.lower(Producto.categoria))).all()
    return [{"nombre": c, "productos": n} for c, n in filas]


@router.get("/productos")
def listar_productos(db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_actual)):
    consulta, _stock, _estado = consulta_stock()
    con_receta = set(db.scalars(select(RecetaInsumo.producto_id).distinct()).all())
    presentaciones = presentaciones_por_producto(db)
    vencimientos = proximos_vencimientos(db)
    por_almacen = stock_por_almacen(db)
    return [
        {
            **(montos(p, stock) if es_admin(usuario) else {}),
            "id": p.id,
            "codigo": p.codigo,
            "nombre": p.nombre,
            "tipo": p.tipo,
            "unidad": p.unidad,
            "stock": stock,
            "stock_minimo": p.stock_minimo,
            "estado": estado,
            "activo": p.activo,
            "proveedor_id": p.proveedor_id,
            "tiene_receta": p.id in con_receta,
            "presentaciones": presentaciones.get(p.id, []),
            "usa_lotes": p.usa_lotes,
            "vida_util_dias": p.vida_util_dias,
            "fiscalizado": p.fiscalizado,
            "categoria": p.categoria,
            "vencimiento": vencimientos.get(p.id) if p.usa_lotes else None,
            "stock_almacenes": {str(a): st for a, st in por_almacen.get(p.id, {}).items()},
        }
        for p, stock, _ultimo, estado in db.execute(consulta.order_by(Producto.codigo)).all()
    ]
