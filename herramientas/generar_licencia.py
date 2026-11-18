"""Generador de licencias. SOLO para quien vende la app: necesita la clave privada.

Primera vez (una sola vez en la vida del producto):
    python herramientas/generar_licencia.py --crear-claves
  Crea privado/clave_privada.txt y escribe la clave pública dentro de licencia.py.
  GUARDA UNA COPIA de privado/clave_privada.txt fuera de la PC (USB, gestor de contraseñas).
  Si se pierde, no podrás crear licencias para la versión ya instalada en tus clientes.
  NUNCA la subas a GitHub ni la mandes a nadie.

Crear una licencia (pregunta los datos):
    herramientas\\generar_licencia.bat
o sin preguntas:
    python herramientas/generar_licencia.py --empresa "Clorandina S.A.C." --ruc 20123456789 [--equipo ABCD-1234-EF56] [--dias 15]
"""
import argparse
import csv
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("INVENTARIO_DB", str(RAIZ / "inventario.db"))   # licencia.py la necesita al importarse
import licencia  # noqa: E402

PRIVADO = RAIZ / "privado"
CLAVE_PRIVADA = PRIVADO / "clave_privada.txt"
EMITIDAS = PRIVADO / "licencias"


def crear_claves():
    if CLAVE_PRIVADA.exists():
        sys.exit(f"Ya existe {CLAVE_PRIVADA}. No se reemplaza: las licencias ya vendidas dejarían de servir.")
    PRIVADO.mkdir(exist_ok=True)
    secreto = os.urandom(32)
    CLAVE_PRIVADA.write_text(secreto.hex() + "\n", encoding="utf-8")
    publica = licencia.publica_de(secreto).hex()
    ruta = RAIZ / "licencia.py"
    texto = ruta.read_text(encoding="utf-8")
    texto = re.sub(r'^CLAVE_PUBLICA = ".*"$', f'CLAVE_PUBLICA = "{publica}"', texto, count=1, flags=re.M)
    ruta.write_text(texto, encoding="utf-8")
    print("Claves creadas.")
    print(f"  Clave privada (secreta): {CLAVE_PRIVADA}")
    print(f"  Clave pública (ya está en licencia.py): {publica}")
    print("Guarda una copia de la clave privada fuera de esta PC. No la subas a GitHub.")


def secreto() -> bytes:
    if not CLAVE_PRIVADA.exists():
        sys.exit("No hay clave privada. Primero: python herramientas/generar_licencia.py --crear-claves")
    s = bytes.fromhex(CLAVE_PRIVADA.read_text(encoding="utf-8").strip())
    if licencia.publica_de(s).hex() != licencia.CLAVE_PUBLICA:
        sys.exit("La clave privada no corresponde a la clave pública de licencia.py. Revisa los archivos.")
    return s


def preguntar(texto: str, defecto: str = "") -> str:
    r = input(f"{texto}{f' [{defecto}]' if defecto else ''}: ").strip()
    return r or defecto


def emitir(empresa: str, ruc: str, equipo: str, dias: int, soporte: str = "") -> str:
    empresa, ruc, equipo, soporte = empresa.strip(), ruc.strip(), equipo.strip().upper(), soporte.strip().lower()
    if soporte and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", soporte):
        sys.exit("El correo de soporte no es válido")
    if not empresa:
        sys.exit("Falta el nombre de la empresa")
    if ruc and not (ruc.isdigit() and len(ruc) == 11):
        sys.exit("El RUC debe tener 11 números")
    if equipo and not re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", equipo):
        sys.exit("El código de PC tiene la forma ABCD-1234-EF56 (lo muestra la pantalla de activación)")
    datos = {"empresa": empresa, "ruc": ruc, "emitida": date.today().isoformat()}
    if equipo:
        datos["equipo"] = equipo
    if dias:
        datos["vence"] = (date.today() + timedelta(days=dias)).isoformat()
    if soporte:   # a dónde llega el reporte de estado (el cliente lo ve y decide si lo activa)
        datos["soporte"] = soporte
    clave = licencia.crear_clave(secreto(), datos)
    if not equipo:   # comprobación: la clave recién creada tiene que ser válida
        licencia.leer_clave(clave)

    EMITIDAS.mkdir(parents=True, exist_ok=True)
    nombre = re.sub(r"[^A-Za-z0-9]+", "-", f"{date.today()}_{ruc or empresa}").strip("-")
    archivo = EMITIDAS / f"{nombre}{'_demo' if dias else ''}.txt"
    archivo.write_text(
        f"Licencia de Inventario GVA\n\nEmpresa: {empresa}\n" + (f"RUC: {ruc}\n" if ruc else "") +
        (f"Solo para la PC: {equipo}\n" if equipo else "") +
        (f"Demostración: vence el {date.fromisoformat(datos['vence']):%d/%m/%Y}\n" if dias else "Licencia permanente (pago único)\n") +
        f"\nCómo activarla: abre la app y, en la pantalla «Activa tu licencia», pega esta clave completa:\n\n{clave}\n",
        encoding="utf-8")
    nuevo = not (EMITIDAS / "emitidas.csv").exists()
    with open(EMITIDAS / "emitidas.csv", "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if nuevo:
            w.writerow(["Fecha", "Empresa", "RUC", "PC", "Vence", "Archivo"])
        w.writerow([date.today().isoformat(), empresa, ruc, equipo, datos.get("vence", ""), archivo.name])
    print(f"\nLicencia para {empresa}" + (f" (demo hasta {datos['vence']})" if dias else " (permanente)"))
    print(f"Guardada en: {archivo}\n\n{clave}\n")
    return clave


if __name__ == "__main__":
    a = argparse.ArgumentParser(description="Generador de licencias de Inventario GVA")
    a.add_argument("--crear-claves", action="store_true")
    a.add_argument("--empresa")
    a.add_argument("--ruc", default="")
    a.add_argument("--equipo", default="", help="código de la PC (opcional)")
    a.add_argument("--dias", type=int, default=0, help="días de demostración (0 = permanente)")
    a.add_argument("--soporte", default="", help="tu correo para el reporte de estado (opcional)")
    args = a.parse_args()
    if args.crear_claves:
        crear_claves()
    elif args.empresa:
        emitir(args.empresa, args.ruc, args.equipo, args.dias, args.soporte)
    else:
        print("Nueva licencia de Inventario GVA\n")
        emitir(preguntar("Nombre de la empresa (como debe salir en la app)"),
               preguntar("RUC (11 números, Enter si no tiene)"),
               preguntar("Código de la PC (Enter = funciona en cualquier PC)"),
               int(preguntar("Días de demostración (Enter = permanente)", "0") or 0),
               preguntar("Tu correo para el reporte de estado (Enter = ninguno)"))
        input("Presiona Enter para cerrar")
