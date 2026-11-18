import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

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
