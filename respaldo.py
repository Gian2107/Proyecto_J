"""Copias de seguridad de la base de datos.

Uso manual:  .\\venv\\Scripts\\python.exe respaldo.py
El servidor además hace una copia automática cada 24 horas.
"""
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from database import RUTA_BD

CONSERVAR = 30  # cantidad de copias que se guardan; las más antiguas se borran
CADA = timedelta(hours=24)


def carpeta_respaldos() -> Path:
    """INVENTARIO_RESPALDOS si está definida; si no, OneDrive; si no, ./respaldos."""
    elegida = os.environ.get("INVENTARIO_RESPALDOS")
    if elegida:
        return Path(elegida)
    onedrive = os.environ.get("OneDrive")
    if onedrive and Path(onedrive).is_dir():
        return Path(onedrive) / "Respaldos Inventario Jomatur"
    return Path(__file__).parent / "respaldos"


def copias(carpeta: Path | None = None) -> list[Path]:
    carpeta = carpeta or carpeta_respaldos()
    return sorted(carpeta.glob("inventario_*.db")) if carpeta.is_dir() else []


def hacer_respaldo() -> Path:
    carpeta = carpeta_respaldos()
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"inventario_{datetime.now():%Y-%m-%d_%H%M%S}"
    destino = carpeta / f"{nombre}.db"
    n = 2
    while destino.exists():  # dos copias en el mismo segundo
        destino = carpeta / f"{nombre}_{n}.db"
        n += 1

    # La copia con la API de SQLite es segura aunque el servidor esté escribiendo
    origen = sqlite3.connect(RUTA_BD)
    copia = sqlite3.connect(destino)
    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()

    for vieja in copias(carpeta)[:-CONSERVAR]:
        vieja.unlink()
    return destino


def ultimo_respaldo() -> datetime | None:
    lista = copias()
    return datetime.fromtimestamp(lista[-1].stat().st_mtime) if lista else None


def respaldar_si_toca() -> Path | None:
    """Hace una copia si nunca se hizo o si la última tiene más de 24 horas."""
    ultimo = ultimo_respaldo()
    if ultimo and datetime.now() - ultimo < CADA:
        return None
    return hacer_respaldo()


if __name__ == "__main__":
    ruta = hacer_respaldo()
    print(f"Respaldo guardado en:\n  {ruta}")
    print(f"Hay {len(copias())} copias en esa carpeta (se guardan las últimas {CONSERVAR}).")
