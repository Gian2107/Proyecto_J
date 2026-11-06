import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

# Ruta fija junto a este archivo, para no depender de la carpeta desde donde se arranca.
# INVENTARIO_DB permite usar otra base (por ejemplo, una de prueba).
RUTA_BD = Path(os.environ.get("INVENTARIO_DB", Path(__file__).parent / "inventario.db"))

engine = create_engine(
    f"sqlite:///{RUTA_BD}",
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass
