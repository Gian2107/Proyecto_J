"""Copias de seguridad de la base de datos.

Uso manual:  .\\venv\\Scripts\\python.exe respaldo.py
El servidor además hace una copia automática cada 24 horas.
"""
import json
import os
import re
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from database import RUTA_BD

CONSERVAR = 30  # cantidad de copias que se guardan; las más antiguas se borran
CADA = timedelta(hours=24)
POCO_ESPACIO = 1024 ** 3   # menos de 1 GB libre en el disco del inventario: se avisa
ATRASO = timedelta(hours=30)   # copia externa sin actualizarse en este tiempo: se avisa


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
    """Las copias de la más vieja a la más nueva. Por fecha del archivo y luego por nombre: dos copias del
    mismo segundo, una con etiqueta («_antes-de-…»), por nombre solo quedarían en otro orden."""
    carpeta = carpeta or carpeta_respaldos()
    if not carpeta.is_dir():
        return []
    # Solo las que hizo la app (inventario_2026-11-24_220324[_etiqueta][_2].db): al podar no se borra nada ajeno
    return sorted((r for r in carpeta.glob("inventario_*.db") if NOMBRE_COPIA.match(r.name)),
                  key=lambda r: (r.stat().st_mtime_ns, r.name))


NOMBRE_COPIA = re.compile(r"^inventario_\d{4}-\d{2}-\d{2}_\d{6}(_[\w.-]+)?\.db$")   # etiqueta: «antes-de-la-version-2026.11.30.0119»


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


# ---------- Segunda copia fuera del equipo (USB, otro disco, carpeta de red) ----------
# Si el disco del servidor se malogra, lo roban o entra un virus, las copias de la carpeta
# de respaldos se pierden con él. Cada copia nueva se duplica en esta otra carpeta.
DEFECTO_EXTERNA = {"carpeta": "", "ultimo_ok": None, "ultimo_archivo": None,
                   "ultimo_error": None, "error_desde": None, "aviso_enviado": None}


def ruta_externa() -> Path:
    return RUTA_BD.parent / "copia_externa.json"


def leer_externa() -> dict:
    try:
        return {**DEFECTO_EXTERNA, **json.loads(ruta_externa().read_text(encoding="utf-8"))}
    except (FileNotFoundError, ValueError):
        return dict(DEFECTO_EXTERNA)


def guardar_externa(config: dict) -> None:
    ruta_externa().write_text(json.dumps({**DEFECTO_EXTERNA, **config}, ensure_ascii=False, indent=2), encoding="utf-8")


def mismo_disco(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _mensaje(e: OSError, carpeta: Path) -> str:
    if isinstance(e, PermissionError):
        return f"No hay permiso para escribir en {carpeta}"
    if isinstance(e, FileNotFoundError) or not carpeta.exists():
        return f"No se encuentra {carpeta}. ¿Está conectado el disco o el USB?"
    return f"No se pudo copiar a {carpeta}: {e.strerror or e}"


def carpeta_del_sistema(carpeta: Path) -> bool:
    """La carpeta es (o está dentro de) Windows, Program Files, ProgramData o la raíz del disco del sistema.
    En modo servidor la app corre como la cuenta del sistema: no debe escribir ni borrar ahí lo que pida un
    administrador de la app, que no tiene por qué serlo de Windows."""
    normal = lambda p: os.path.normcase(os.path.abspath(str(p))).rstrip("\\/")
    ruta = normal(carpeta)
    sistema = os.environ.get("SystemDrive", "C:") + "\\"
    if ruta == normal(sistema):
        return True
    prohibidas = [os.environ.get(v) for v in ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)",
                                               "ProgramW6432", "ProgramData")]   # en modo servidor, los datos están en ProgramData
    for p in filter(None, prohibidas):
        base = normal(p)
        if ruta == base or ruta.startswith(base + os.sep):
            return True
    return False


def validar_carpeta(texto: str) -> Path:
    """Revisa que la carpeta sirva para la copia externa. Lanza ValueError con un mensaje entendible."""
    texto = (texto or "").strip().strip('"')
    if not texto:
        raise ValueError("Escribe la carpeta")
    carpeta = Path(texto)
    if not carpeta.is_absolute() or not carpeta.anchor:
        raise ValueError(r"Escribe la ruta completa, por ejemplo E:\Copias inventario o \\OTRA-PC\Copias")
    if carpeta_del_sistema(carpeta):
        raise ValueError("Esa es una carpeta de Windows o de los programas: elige un USB, otro disco o una carpeta de red")
    if not Path(carpeta.anchor).exists():
        raise ValueError(f"No se encuentra {carpeta.anchor}. ¿Está conectado el disco o el USB?")
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        prueba = carpeta / ".prueba_inventario"
        prueba.write_bytes(b"ok")
        prueba.unlink()
    except OSError as e:
        raise ValueError(_mensaje(e, carpeta))
    if carpeta.resolve() == carpeta_respaldos().resolve():
        raise ValueError("Es la misma carpeta de las copias de siempre: elige otro disco o un USB")
    return carpeta


def copiar_externa(origen: Path | None = None) -> Path | None:
    """Copia una copia de seguridad (por defecto, la más reciente) a la carpeta externa.
    Anota cómo salió; si falla, lanza OSError con un mensaje entendible."""
    config = leer_externa()
    if not config["carpeta"]:
        return None
    carpeta = Path(config["carpeta"])
    if origen is None:
        lista = copias()
        origen = lista[-1] if lista else hacer_respaldo()
    try:
        if not carpeta.is_dir():
            raise FileNotFoundError(str(carpeta))
        if shutil.disk_usage(carpeta).free < origen.stat().st_size * 2:
            raise OSError(0, f"no queda espacio en {carpeta}")
        parcial = carpeta / (origen.name + ".parcial")
        shutil.copyfile(origen, parcial)        # primero con otro nombre: una copia a medias nunca parece buena
        destino = carpeta / origen.name
        os.replace(parcial, destino)
        for vieja in copias(carpeta)[:-CONSERVAR]:
            vieja.unlink()
    except OSError as e:
        mensaje = _mensaje(e, carpeta) if not (e.errno == 0 and e.strerror) else f"No se pudo copiar: {e.strerror}"
        config.update(ultimo_error=mensaje, error_desde=config["error_desde"] or datetime.now().isoformat(timespec="seconds"))
        guardar_externa(config)
        raise OSError(mensaje) from e
    config.update(ultimo_ok=datetime.now().isoformat(timespec="seconds"), ultimo_archivo=destino.name,
                  ultimo_error=None, error_desde=None, aviso_enviado=None)
    guardar_externa(config)
    return destino


def externa_si_toca() -> Path | None:
    """Lleva a la carpeta externa la copia más reciente si todavía no está allí.
    Se llama cada hora: si el USB estaba desconectado, se copia en cuanto vuelve."""
    config = leer_externa()
    lista = copias()
    if not config["carpeta"] or not lista or config["ultimo_archivo"] == lista[-1].name:
        return None
    return copiar_externa(lista[-1])


def espacio_libre() -> int | None:
    try:
        return shutil.disk_usage(RUTA_BD.parent).free
    except OSError:
        return None


def problemas() -> list[str]:
    """Lo que pone en riesgo los datos y hay que avisar. Vacío si todo está bien."""
    lista = []
    libre = espacio_libre()
    if libre is not None and libre < POCO_ESPACIO:
        lista.append(f"Queda poco espacio en el disco del inventario ({libre / 1024 ** 2:.0f} MB libres). "
                     "Si se llena, la información se puede dañar.")
    config = leer_externa()
    if config["carpeta"] and config["error_desde"]:
        desde = datetime.fromisoformat(config["error_desde"])
        if datetime.now() - desde >= timedelta(hours=24):
            lista.append(f"La copia en {config['carpeta']} falla desde el {desde:%d/%m/%Y %H:%M}: {config['ultimo_error']}")
    elif config["carpeta"] and config["ultimo_ok"] and datetime.now() - datetime.fromisoformat(config["ultimo_ok"]) > ATRASO:
        lista.append(f"La copia en {config['carpeta']} no se actualiza desde el "
                     f"{datetime.fromisoformat(config['ultimo_ok']):%d/%m/%Y %H:%M}.")
    return lista


if __name__ == "__main__":
    ruta = hacer_respaldo()
    print(f"Respaldo guardado en:\n  {ruta}")
    print(f"Hay {len(copias())} copias en esa carpeta (se guardan las últimas {CONSERVAR}).")
