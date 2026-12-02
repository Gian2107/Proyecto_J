import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

import tipos

# Ruta fija junto a este archivo, para no depender de la carpeta desde donde se arranca.
# INVENTARIO_DB permite usar otra base (por ejemplo, una de prueba).
RUTA_BD = Path(os.environ.get("INVENTARIO_DB", Path(__file__).parent / "inventario.db"))

engine = create_engine(
    f"sqlite:///{RUTA_BD}",
    # timeout: si otra operación tiene el bloqueo de escritura, esperar hasta 15 s en vez de fallar
    connect_args={"check_same_thread": False, "timeout": 15},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


# Columnas agregadas después de la primera versión. create_all no modifica
# tablas que ya existen, así que se agregan a mano en bases antiguas.
COLUMNAS_NUEVAS = {
    "productos": {
        "activo": "BOOLEAN NOT NULL DEFAULT 1",
        "costo": "FLOAT NOT NULL DEFAULT 0",
        "precio": "FLOAT NOT NULL DEFAULT 0",
        "proveedor_id": "INTEGER",
        "rinde": "FLOAT NOT NULL DEFAULT 1",
        "usa_lotes": "BOOLEAN NOT NULL DEFAULT 0",
        "vida_util_dias": "INTEGER NOT NULL DEFAULT 0",
        "fiscalizado": "BOOLEAN NOT NULL DEFAULT 0",
        "categoria": "VARCHAR(60) NOT NULL DEFAULT ''",
    },
    "almacenes": {
        "reproceso": "BOOLEAN NOT NULL DEFAULT 0",
    },
    "sesiones": {
        "ultima_actividad": "DATETIME",
    },
    "intentos_fallidos": {
        "origen": "VARCHAR(64)",
    },
    "movimientos": {
        "usuario_id": "INTEGER",
        "anulado": "BOOLEAN NOT NULL DEFAULT 0",
        "anulado_por": "VARCHAR(100)",
        "anulado_motivo": "VARCHAR(200)",
        "anulado_fecha": "DATETIME",
        "costo_unitario": "FLOAT",
        "precio_unitario": "FLOAT",
        "proveedor_id": "INTEGER",
        "origen_id": "INTEGER",
        "presentacion": "VARCHAR(60)",
        "cantidad_presentacion": "FLOAT",
        "lote_id": "INTEGER",
        "almacen_id": "INTEGER",
        "tipo": "VARCHAR(20) NOT NULL DEFAULT ''",
        "documento": "VARCHAR(60) NOT NULL DEFAULT ''",
        "cliente": "VARCHAR(120) NOT NULL DEFAULT ''",
        "registrado": "DATETIME",
        "corregido_por": "VARCHAR(100)",
        "corregido_fecha": "DATETIME",
    },
}


def columnas_faltantes() -> list[tuple[str, str, str]]:
    faltan = []
    with engine.connect() as con:
        for tabla, columnas in COLUMNAS_NUEVAS.items():
            existentes = {fila[1] for fila in con.exec_driver_sql(f"PRAGMA table_info({tabla})")}
            faltan += [(tabla, col, tipo) for col, tipo in columnas.items() if col not in existentes]
    return faltan


def actualizar_esquema():
    faltan = columnas_faltantes()
    with engine.begin() as con:
        for tabla, col, tipo in faltan:
            con.exec_driver_sql(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}")


# ---------- Migraciones numeradas ----------
# Agregar una columna basta con COLUMNAS_NUEVAS. Todo lo demás (cambiar datos, renombrar, mover) va aquí:
# cada migración tiene un número, se aplica UNA vez, en orden y dentro de una transacción (si falla,
# la base queda como estaba). SQLite guarda el número de la última aplicada en PRAGMA user_version.
# Una base recién creada ya nace con el esquema actual: se marca con el último número sin aplicar nada.
def _m1_limpiar_decimales(con) -> None:
    """Quita la «basura» binaria de los decimales guardados (0.30000000000000004 → 0.3). A 6 decimales,
    lo mismo que usa la app para cantidades y costos por unidad: no cambia ningún valor real."""
    con.exec_driver_sql("UPDATE productos SET costo = round(costo, 6), precio = round(precio, 6), "
                        "stock_minimo = round(stock_minimo, 6)")
    con.exec_driver_sql("UPDATE movimientos SET cantidad = round(cantidad, 6), "
                        "costo_unitario = round(costo_unitario, 6), precio_unitario = round(precio_unitario, 6), "
                        "cantidad_presentacion = round(cantidad_presentacion, 6)")


MIGRACIONES = (
    (1, "Decimales limpios en costos, precios y cantidades", _m1_limpiar_decimales),
)
ULTIMA_MIGRACION = MIGRACIONES[-1][0]


def version_esquema() -> int:
    with engine.connect() as con:
        return con.exec_driver_sql("PRAGMA user_version").scalar() or 0


def base_nueva() -> bool:
    """Todavía no tiene tablas (se llama ANTES de create_all)."""
    with engine.connect() as con:
        return con.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'movimientos'").first() is None


def marcar_al_dia() -> None:
    with engine.begin() as con:
        con.exec_driver_sql(f"PRAGMA user_version = {ULTIMA_MIGRACION}")


def migraciones_pendientes() -> list[tuple[int, str]]:
    actual = version_esquema()
    return [(n, descripcion) for n, descripcion, _f in MIGRACIONES if n > actual]


def migrar() -> list[int]:
    """Aplica las que falten, una por una. Devuelve los números aplicados."""
    aplicadas = []
    actual = version_esquema()
    for numero, _descripcion, funcion in MIGRACIONES:
        if numero <= actual:
            continue
        with engine.begin() as con:
            funcion(con)
            con.exec_driver_sql(f"PRAGMA user_version = {numero}")
        aplicadas.append(numero)
    return aplicadas


# ---------- Stock ya calculado ----------
# Sumar todos los movimientos en cada pantalla se vuelve lento con cientos de miles de movimientos.
# La tabla stock_actual guarda la suma por producto y almacén (y la fecha del último movimiento).
# La mantiene SQLite con triggers, así que vale para cualquier forma de escribir movimientos
# (entradas, salidas, anulaciones, traslados, conteos, importaciones, restauraciones…).
# Lo que no tiene almacén se guarda con almacen_id = 0.
_ALMACEN = "COALESCE({0}.almacen_id, 0)"
_ULTIMO = ("(SELECT MAX(fecha) FROM movimientos m WHERE m.producto_id = {0}.producto_id "
           "AND COALESCE(m.almacen_id, 0) = COALESCE({0}.almacen_id, 0) AND m.anulado = 0)")
_SUMAR = (f"INSERT INTO stock_actual (producto_id, almacen_id, stock, ultimo) "
          f"VALUES (NEW.producto_id, {_ALMACEN.format('NEW')}, NEW.cantidad, NEW.fecha) "
          f"ON CONFLICT (producto_id, almacen_id) DO UPDATE SET stock = stock + excluded.stock, "
          f"ultimo = MAX(COALESCE(ultimo, excluded.ultimo), excluded.ultimo);")
_RESTAR = (f"UPDATE stock_actual SET stock = stock - OLD.cantidad, ultimo = {_ULTIMO.format('OLD')} "
           f"WHERE producto_id = OLD.producto_id AND almacen_id = {_ALMACEN.format('OLD')};")
TRIGGERS_STOCK = {
    "stock_al_insertar": f"""CREATE TRIGGER stock_al_insertar AFTER INSERT ON movimientos
        WHEN NEW.anulado = 0 BEGIN {_SUMAR} END""",
    # Anular, cambiar de almacén o corregir: se resta lo de antes y se suma lo nuevo
    "stock_al_cambiar": f"""CREATE TRIGGER stock_al_cambiar
        AFTER UPDATE OF producto_id, cantidad, anulado, almacen_id, fecha ON movimientos BEGIN
        UPDATE stock_actual SET stock = stock - OLD.cantidad
          WHERE OLD.anulado = 0 AND producto_id = OLD.producto_id AND almacen_id = {_ALMACEN.format('OLD')};
        INSERT INTO stock_actual (producto_id, almacen_id, stock, ultimo)
          SELECT NEW.producto_id, {_ALMACEN.format('NEW')}, NEW.cantidad, NEW.fecha WHERE NEW.anulado = 0
          ON CONFLICT (producto_id, almacen_id) DO UPDATE SET stock = stock + excluded.stock;
        UPDATE stock_actual SET ultimo = {_ULTIMO.format('OLD')}
          WHERE producto_id = OLD.producto_id AND almacen_id = {_ALMACEN.format('OLD')};
        UPDATE stock_actual SET ultimo = {_ULTIMO.format('NEW')}
          WHERE producto_id = NEW.producto_id AND almacen_id = {_ALMACEN.format('NEW')};
    END""",
    "stock_al_borrar": f"""CREATE TRIGGER stock_al_borrar AFTER DELETE ON movimientos
        WHEN OLD.anulado = 0 BEGIN {_RESTAR} END""",
}
# Por producto: la ficha, los lotes y los recálculos. Por fecha: el historial y el resumen; lleva además
# las columnas que usan esos totales para que SQLite no tenga que leer la tabla (con un millón de
# movimientos, el resumen pasa de ~1 s a ~0,1 s). No ejecutar ANALYZE: con sus estadísticas SQLite
# prefiere recorrer por producto y el resumen tarda 12 s en vez de milisegundos.
INDICES = {
    # Con cantidad y fecha, recalcular stock_actual al arrancar lee solo el índice (1 s en vez de 14 s con un millón)
    "ix_movimientos_por_producto": "CREATE INDEX IF NOT EXISTS ix_movimientos_por_producto ON movimientos "
                                   "(producto_id, anulado, almacen_id, cantidad, fecha)",
    # Los reportes filtran por fecha y tipo: se leen solo del índice
    "ix_movimientos_por_fecha_tipo": "CREATE INDEX IF NOT EXISTS ix_movimientos_por_fecha_tipo ON movimientos "
                                     "(fecha, anulado, tipo, producto_id, cantidad, costo_unitario, precio_unitario)",
    # Solo los movimientos sin tipo (casi nunca hay): completarlos al arrancar no recorre toda la tabla
    "ix_movimientos_sin_tipo": "CREATE INDEX IF NOT EXISTS ix_movimientos_sin_tipo ON movimientos (id) WHERE tipo = ''",
}
INDICES_VIEJOS = ["ix_movimientos_fecha", "ix_movimientos_producto", "ix_movimientos_por_fecha"]


def preparar_stock() -> None:
    """Índices, triggers y stock recalculado desde cero (se hace en cada arranque y al restaurar:
    así cualquier copia vieja o diferencia queda corregida)."""
    with engine.begin() as con:
        for nombre in INDICES_VIEJOS:
            con.exec_driver_sql(f"DROP INDEX IF EXISTS {nombre}")
        for sql in INDICES.values():
            con.exec_driver_sql(sql)
        for nombre, sql in TRIGGERS_STOCK.items():
            con.exec_driver_sql(f"DROP TRIGGER IF EXISTS {nombre}")
            con.exec_driver_sql(sql)
        con.exec_driver_sql("DELETE FROM stock_actual")
        con.exec_driver_sql(
            "INSERT INTO stock_actual (producto_id, almacen_id, stock, ultimo) "
            "SELECT producto_id, COALESCE(almacen_id, 0), SUM(cantidad), MAX(fecha) FROM movimientos "
            "WHERE anulado = 0 GROUP BY producto_id, almacen_id")
        # Tipo de cada movimiento: se completa en los que no lo tienen (bases o copias de antes de este campo),
        # y un trigger lo pone en los que se escriban sin él (importaciones, SQL directo)
        con.exec_driver_sql(f"UPDATE movimientos SET tipo = {tipos.caso_sql()} WHERE tipo = ''")
        con.exec_driver_sql("DROP TRIGGER IF EXISTS movimientos_tipo")
        con.exec_driver_sql(
            "CREATE TRIGGER movimientos_tipo AFTER INSERT ON movimientos WHEN NEW.tipo = '' "
            f"BEGIN UPDATE movimientos SET tipo = {tipos.caso_sql('NEW.motivo')} WHERE id = NEW.id; END")
