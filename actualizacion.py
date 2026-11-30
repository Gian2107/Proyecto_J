"""Actualizaciones desde la app, sin ir donde el cliente.

El proveedor arma un paquete con herramientas/construir_actualizacion.py: un .zip con la carpeta
app/ nueva, un manifiesto (versión, huella de cada archivo, versiones de Python y de los paquetes)
y la firma del manifiesto con la misma clave privada de las licencias. El administrador del
cliente lo sube en Ajustes; la app lo revisa, hace una copia de seguridad, deja la carpeta nueva
junto a la actual y lanza actualizador.py, que cambia las carpetas, reinicia el inventario y, si
la versión nueva no arranca, vuelve sola a la anterior.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from importlib import metadata
from pathlib import Path

import licencia

AQUI = Path(__file__).resolve().parent
PRODUCTO = "InventarioGVA"
MAX_PAQUETE = 40 * 1024 * 1024


class PaqueteInvalido(Exception):
    pass


def version_tupla(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in version.strip().split("."))
    except ValueError:
        return ()


def version_actual() -> str:
    archivo = AQUI / "version.txt"
    return archivo.read_text(encoding="utf-8").strip() if archivo.exists() else "copia de desarrollo"


def nombre_actual() -> str:
    """Nombre que ve el cliente (por ejemplo «Alfa 2.0»); vacío si la versión no tiene nombre."""
    archivo = AQUI / "nombre_version.txt"
    return archivo.read_text(encoding="utf-8").strip() if archivo.exists() else ""


def texto_version(version: str, nombre: str = "") -> str:
    return f"{nombre} ({version})" if nombre else version


def raiz_instalada() -> Path | None:
    """Carpeta de la instalación (la que tiene python/ y app/). None en una copia de desarrollo."""
    raiz = AQUI.parent
    if AQUI.name == "app" and (raiz / "python" / "pythonw.exe").exists():
        return raiz
    return None


def huella(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def manifiesto_bytes(manifiesto: dict) -> bytes:
    """Siempre la misma forma de escribirlo: es lo que se firma."""
    return json.dumps(manifiesto, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def leer_paquete(contenido: bytes, publica: str | None = None) -> tuple[dict, zipfile.ZipFile]:
    """Abre el paquete y revisa firma y archivos. Lanza PaqueteInvalido con un mensaje entendible."""
    if len(contenido) > MAX_PAQUETE:
        raise PaqueteInvalido("El archivo es demasiado grande para ser una actualización")
    try:
        z = zipfile.ZipFile(io.BytesIO(contenido))
        manifiesto = json.loads(z.read("manifiesto.json"))
        firma = bytes.fromhex(z.read("firma.txt").decode().strip())
    except (zipfile.BadZipFile, KeyError, ValueError, UnicodeDecodeError):
        raise PaqueteInvalido("Este archivo no es una actualización del inventario")
    if manifiesto.get("producto") != PRODUCTO:
        raise PaqueteInvalido("Esta actualización es de otro programa")
    if not licencia.verificar_firma(bytes.fromhex(publica or licencia.CLAVE_PUBLICA), manifiesto_bytes(manifiesto), firma):
        raise PaqueteInvalido("La firma no es válida: este archivo no viene de tu proveedor o fue modificado")
    archivos = manifiesto.get("archivos") or {}
    nombres = {n for n in z.namelist() if not n.endswith("/")} - {"manifiesto.json", "firma.txt"}
    if nombres != set(archivos):
        raise PaqueteInvalido("Al paquete le faltan o le sobran archivos: pide a tu proveedor que lo envíe de nuevo")
    for nombre, esperada in archivos.items():
        if not nombre.startswith("app/") or ".." in Path(nombre).parts:
            raise PaqueteInvalido("El paquete tiene una ruta no permitida")
        if huella(z.read(nombre)) != esperada:
            raise PaqueteInvalido("Un archivo del paquete está dañado: pide a tu proveedor que lo envíe de nuevo")
    if not version_tupla(manifiesto.get("version", "")):
        raise PaqueteInvalido("La actualización no dice qué versión es")
    return manifiesto, z


def paquetes_instalados(nombres) -> dict[str, str | None]:
    resultado = {}
    for nombre in nombres:
        try:
            resultado[nombre] = metadata.version(nombre)
        except metadata.PackageNotFoundError:
            resultado[nombre] = None
    return resultado


def revisar(manifiesto: dict) -> str | None:
    """Motivo por el que no se puede aplicar (None si se puede)."""
    actual = version_actual()
    if version_tupla(actual) and version_tupla(manifiesto["version"]) <= version_tupla(actual):
        return f"Ya tienes la versión {actual}, que es igual o más nueva que esta ({manifiesto['version']})"
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    if manifiesto.get("python") != python:
        return "Esta actualización necesita el instalador completo (cambió Python). Pídeselo a tu proveedor."
    distintos = [n for n, v in paquetes_instalados(manifiesto.get("paquetes", {})).items()
                 if v != manifiesto["paquetes"][n]]
    if distintos:
        return ("Esta actualización necesita el instalador completo (cambiaron componentes: " +
                ", ".join(sorted(distintos)) + "). Pídeselo a tu proveedor.")
    return None


# ---------- Aplicar ----------
def preparar(z: zipfile.ZipFile, manifiesto: dict, raiz: Path) -> Path:
    """Deja la versión nueva en raiz/app.nueva (sin tocar la que está funcionando)."""
    nueva = raiz / "app.nueva"
    shutil.rmtree(nueva, ignore_errors=True)
    for nombre in manifiesto["archivos"]:
        destino = raiz / ("app.nueva/" + nombre[len("app/"):])
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(z.read(nombre))
    # Lo que no viene en el paquete pero es de cada instalación (por ejemplo, __pycache__ propio) no se copia:
    # la versión nueva trae sus propios .pyc
    return nueva


def ruta_estado(datos: Path) -> Path:
    return datos / "actualizacion.json"


def leer_estado(datos: Path) -> dict | None:
    try:
        return json.loads(ruta_estado(datos).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def lanzar_actualizador(raiz: Path, datos: Path, puerto: int, version: str, anterior: str,
                        nombre: str = "", nombre_anterior: str = "") -> None:
    """Corre fuera de este proceso: espera a que el inventario se apague, cambia las carpetas y lo vuelve a abrir."""
    script = datos / "actualizador.py"
    shutil.copyfile(raiz / "app.nueva" / "actualizador.py", script)
    # -I (modo aislado): la carpeta del script no entra en sys.path, así un archivo dejado en la carpeta de datos
    # (por ejemplo json.py) no se importa en lugar de la biblioteca estándar. Implica también -E y -s.
    argumentos = [str(raiz / "python" / "pythonw.exe"), "-I", str(script),
                  "--raiz", str(raiz), "--datos", str(datos), "--puerto", str(puerto),
                  "--pid", str(os.getpid()), "--version", version, "--anterior", anterior,
                  "--nombre", nombre, "--nombre-anterior", nombre_anterior,
                  "--arranque", json.dumps(sys.argv[1:])]
    base = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        # Fuera del grupo de procesos del Programador de tareas: si no, se cerraría junto con el inventario
        subprocess.Popen(argumentos, cwd=str(raiz), creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB,
                         close_fds=True)
    except OSError:
        subprocess.Popen(argumentos, cwd=str(raiz), creationflags=base, close_fds=True)
    ruta_estado(datos).write_text(json.dumps({
        "resultado": "en curso", "version": version, "anterior": anterior,
        "nombre": nombre, "nombre_anterior": nombre_anterior,
        "fecha": datetime.now().strftime("%d/%m/%Y %H:%M")}, ensure_ascii=False), encoding="utf-8")
