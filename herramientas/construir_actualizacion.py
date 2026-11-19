"""Arma un paquete de actualización para enviar a los clientes (SOLO el proveedor: necesita la clave privada).

    .\\venv\\Scripts\\python.exe herramientas\\construir_actualizacion.py --nombre "Alfa 2.0" --novedades "Qué trae esta versión"

Deja en dist/ un archivo ActualizacionInventarioGVA-<versión>.gva (unos pocos MB). El cliente lo sube en
Ajustes > Licencia y ayuda > Actualizar. Va firmado con la misma clave de las licencias: la app rechaza
cualquier paquete que no venga de ti o que haya sido modificado.

Solo trae la carpeta app/. Si cambiaste la versión de Python o de algún paquete (pip install …), la app
pedirá el instalador completo (construir_instalador.py).
"""
import argparse
import os
import platform
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "herramientas"))
os.environ.setdefault("INVENTARIO_DB", str(RAIZ / "dist" / "sin-uso.db"))   # licencia.py la necesita al importarse

import actualizacion  # noqa: E402
import construir_instalador as ci  # noqa: E402
from generar_licencia import secreto  # noqa: E402
import licencia  # noqa: E402


def construir(novedades: str, salida: Path | None = None, clave: bytes | None = None,
              version: str | None = None, nombre: str = "") -> Path:
    version = version or ci.VERSION
    clave = clave or secreto()
    trabajo = Path(tempfile.mkdtemp(prefix="gva-actualizacion"))
    try:
        nombre = nombre.strip()[:40]
        ci.armar_app(trabajo / "app", version, nombre)
        archivos = {}
        for ruta in sorted((trabajo / "app").rglob("*")):
            if ruta.is_file():
                archivos[ruta.relative_to(trabajo).as_posix()] = actualizacion.huella(ruta.read_bytes())
        manifiesto = {
            "producto": actualizacion.PRODUCTO,
            "version": version,
            "nombre": nombre,
            "fecha": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "novedades": novedades.strip(),
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "paquetes": ci.paquetes_app(),
            "archivos": archivos,
        }
        firma = licencia.firmar(clave, actualizacion.manifiesto_bytes(manifiesto))
        parte = "".join(c if c.isalnum() else "-" for c in nombre).strip("-")
        salida = salida or (ci.DIST / f"ActualizacionInventarioGVA-{parte + '-' if parte else ''}{version}.gva")
        salida.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.writestr("manifiesto.json", actualizacion.manifiesto_bytes(manifiesto))
            z.writestr("firma.txt", firma.hex())
            for archivo in archivos:
                z.write(trabajo / archivo, archivo)
        return salida
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description="Arma un paquete de actualización firmado")
    a.add_argument("--nombre", help='Nombre de la versión que ve el cliente, por ejemplo "Alfa 2.0" (opcional)')
    a.add_argument("--novedades", help="Qué trae esta versión (lo ve el cliente antes de actualizar)")
    args = a.parse_args()
    if platform.system() != "Windows":
        sys.exit("Arma la actualización en Windows (los clientes usan Windows).")
    nombre = args.nombre
    if nombre is None:
        nombre = input("Nombre de la versión (por ejemplo Alfa 2.0; Enter para ninguno): ").strip()
    novedades = args.novedades
    if novedades is None:
        print("¿Qué trae esta versión? (lo verá el cliente antes de actualizar). Termina con una línea vacía:")
        lineas = []
        while (linea := input()).strip():
            lineas.append(linea)
        novedades = "\n".join(lineas)
    ruta = construir(novedades, nombre=nombre)
    print(f"Listo: {ruta}  ({ruta.stat().st_size / 1_048_576:.1f} MB)")
    print("Envíalo al cliente: lo sube en Ajustes > Licencia y ayuda > Actualizar.")
