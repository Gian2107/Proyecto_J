"""Arranca el inventario SIN ventana negra (con pythonw.exe) y abre el navegador.

    pythonw arrancar.py                    arranca (si ya está funcionando, solo abre el navegador)
    pythonw arrancar.py --sin-navegador    arranca sin abrir el navegador (para el inicio automático)
    pythonw arrancar.py --detener          detiene el inventario
    --instalado                            usa las carpetas de la versión instalada (lo ponen los accesos directos)
    --puerto 8000                          otro puerto

Lo que antes salía en la ventana negra queda en servidor.log (en la carpeta de datos).
La dirección para los celulares se ve en la app: Ajustes > Conectar celulares.
"""
import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

AQUI = Path(__file__).resolve().parent
TITULO = "Inventario"


def mensaje(texto: str, error: bool = False):
    """Ventana de aviso de Windows (sin consola no hay otra forma de avisar)."""
    if os.environ.get("INVENTARIO_SIN_AVISOS"):   # pruebas automáticas
        print(texto)
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, texto, TITULO, 0x10 if error else 0x40)
    except Exception:
        print(texto)


def preparar_carpetas(instalado: bool) -> Path:
    """Carpeta de datos y variables que lee la app. Devuelve la carpeta de datos."""
    if instalado:
        datos = Path(os.environ["LOCALAPPDATA"]) / "InventarioGVA" / "datos"
        datos.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("INVENTARIO_DB", str(datos / "inventario.db"))
        os.environ.setdefault("INVENTARIO_CORREO", str(datos / "correo.json"))
        onedrive = os.environ.get("OneDrive")
        respaldos = (Path(onedrive) / "Respaldos Inventario GVA") if onedrive and Path(onedrive).is_dir() else datos / "respaldos"
        os.environ.setdefault("INVENTARIO_RESPALDOS", str(respaldos))
        os.environ["INVENTARIO_LICENCIA"] = "1"
        return datos
    return Path(os.environ["INVENTARIO_DB"]).parent if os.environ.get("INVENTARIO_DB") else AQUI


def en_uso(puerto: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", puerto)) == 0


def es_python(pid: int) -> bool:
    """Que el número de proceso guardado siga siendo nuestro Python (y no otro programa)."""
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "python" in r.stdout.lower()


def detener(datos: Path, puerto: int):
    archivo = datos / "servidor.pid"
    pid = int(archivo.read_text().strip() or 0) if archivo.exists() else 0
    # Se detiene aunque todavía esté arrancando (el puerto aún no responde)
    if not pid or not es_python(pid):
        archivo.unlink(missing_ok=True)
        if en_uso(puerto):
            mensaje("El inventario está funcionando, pero no se encontró cómo detenerlo. Reinicia la PC.", error=True)
        else:
            mensaje("El inventario no estaba funcionando.")
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    archivo.unlink(missing_ok=True)
    mensaje("Listo. El inventario se detuvo: nadie podrá usarlo hasta que lo vuelvas a abrir.")


def navegador_app() -> str | None:
    """Edge (viene con Windows) o Chrome: pueden abrir la app en su propia ventana."""
    variables = ["ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"]
    rutas = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    for ruta in rutas:
        for var in variables:
            base = os.environ.get(var)
            if base and (Path(base) / ruta).exists():
                return str(Path(base) / ruta)
    return None


def abrir_app(url: str):
    """En su propia ventana, sin pestañas ni barra de direcciones, como un programa normal."""
    navegador = navegador_app()
    if navegador:
        subprocess.Popen([navegador, f"--app={url}"])
    else:
        webbrowser.open(url)


def abrir_cuando_este_listo(puerto: int):
    for _ in range(120):
        if en_uso(puerto):
            abrir_app(f"http://localhost:{puerto}")
            return
        time.sleep(0.5)


def arrancar(datos: Path, puerto: int, navegador: bool):
    if en_uso(puerto):
        # Ya está funcionando (o el puerto lo usa otro programa): solo se abre la app
        if navegador:
            abrir_app(f"http://localhost:{puerto}")
        return

    # Sin consola, lo que la app escribe va a servidor.log (se empieza de nuevo si crece mucho)
    log = datos / "servidor.log"
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(datos / "servidor.anterior.log")
    salida = open(log, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = salida
    print(f"\n--- {time.strftime('%d/%m/%Y %H:%M:%S')} arranca el inventario en el puerto {puerto} ---")

    (datos / "servidor.pid").write_text(str(os.getpid()))
    if navegador:
        threading.Thread(target=abrir_cuando_este_listo, args=(puerto,), daemon=True).start()
    sys.path.insert(0, str(AQUI))
    os.chdir(AQUI)
    try:
        import uvicorn
        uvicorn.run("main:app", host="0.0.0.0", port=puerto, log_config=None)
    except BaseException as e:
        print(f"El inventario se detuvo por un error: {e!r}")
        if not isinstance(e, (KeyboardInterrupt, SystemExit)):
            mensaje(f"El inventario no pudo arrancar:\n\n{e}\n\nDetalles en {log}", error=True)
        raise
    finally:
        (datos / "servidor.pid").unlink(missing_ok=True)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--instalado", action="store_true")
    a.add_argument("--sin-navegador", action="store_true")
    a.add_argument("--detener", action="store_true")
    a.add_argument("--puerto", type=int)
    args = a.parse_args()
    datos = preparar_carpetas(args.instalado)
    archivo_puerto = datos / "puerto.txt"
    puerto = args.puerto or (int(archivo_puerto.read_text().strip()) if archivo_puerto.exists() else 8000)
    if args.detener:
        detener(datos, puerto)
    else:
        arrancar(datos, puerto, not args.sin_navegador)
