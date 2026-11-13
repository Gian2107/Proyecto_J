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


def hacer_respaldo(etiqueta: str = "", podar: bool = True) -> Path:
    """etiqueta: se agrega al nombre (por ejemplo "antes-de-restaurar").
    podar=False no borra copias viejas (al restaurar, la elegida podría ser la más antigua)."""
    carpeta = carpeta_respaldos()
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"inventario_{datetime.now():%Y-%m-%d_%H%M%S}" + (f"_{etiqueta}" if etiqueta else "")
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

    if podar:
        for vieja in copias(carpeta)[:-CONSERVAR]:
            vieja.unlink()
    return destino


def resumen_copia(ruta: Path) -> dict:
    """Qué hay dentro de una copia, sin abrirla para escribir. ok=False si está dañada."""
    try:
        con = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)
        try:
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                return {"ok": False}
            productos = con.execute("SELECT COUNT(*) FROM productos").fetchone()[0]
            movimientos = con.execute("SELECT COUNT(*), MAX(fecha) FROM movimientos").fetchone()
            usuarios = con.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return {"ok": False}
    return {"ok": True, "productos": productos, "movimientos": movimientos[0],
            "ultimo_movimiento": movimientos[1], "usuarios": usuarios}


def restaurar(ruta: Path) -> None:
    """Reemplaza el contenido de la base por el de la copia (con la API de SQLite, sin borrar el archivo)."""
    origen = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True)
    destino = sqlite3.connect(RUTA_BD, timeout=30)
    try:
        origen.backup(destino)
    finally:
        destino.close()
        origen.close()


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
