"""Arranca el inventario SIN ventana negra (con pythonw.exe) y abre el navegador.

    pythonw arrancar.py                    arranca (si ya está funcionando, solo abre el navegador)
    pythonw arrancar.py --sin-navegador    arranca sin abrir el navegador (para el inicio automático)
    pythonw arrancar.py --detener          detiene el inventario
    --instalado                            usa las carpetas de la versión instalada (lo ponen los accesos directos)
    --servidor                             modo servidor: lo arranca Windows al encender (ver modo_servidor.ps1)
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


class ConHora:
    """Escribe en servidor.log poniendo la fecha y hora al comienzo de cada línea: «[30/11/2026 00:51] …».
    Así el reporte al proveedor sabe cuándo pasó cada error."""

    def __init__(self, archivo):
        self.archivo = archivo
        self.al_inicio = True
        self.candado = threading.Lock()

    def write(self, texto: str) -> int:
        with self.candado:
            partes = []
            for trozo in texto.splitlines(keepends=True):
                if self.al_inicio and trozo.strip():
                    partes.append(time.strftime("[%d/%m/%Y %H:%M] "))
                partes.append(trozo)
                self.al_inicio = trozo.endswith("\n")
            self.archivo.write("".join(partes))
        return len(texto)

    def __getattr__(self, nombre):   # flush, fileno, isatty, encoding…
        return getattr(self.archivo, nombre)


SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SISTEMA, ADMINISTRADORES = "*S-1-5-18", "*S-1-5-32-544"   # SID: valen en Windows en cualquier idioma


def proteger_carpeta(carpeta: Path) -> bool:
    """Modo servidor: la carpeta de datos queda solo para la cuenta del sistema y los administradores.

    Por defecto hereda los permisos de ProgramData, donde cualquier usuario de Windows puede leer la base
    (sesiones, costos) y crear archivos que el inventario, que corre como sistema, usaría (respaldos.txt,
    correo.json…). Se aplica en cada arranque, así también se corrigen las instalaciones anteriores."""
    if os.name != "nt" or not carpeta.is_dir():
        return False
    try:
        r = subprocess.run(["icacls", str(carpeta), "/inheritance:r", "/grant:r",
                            f"{SISTEMA}:(OI)(CI)F", f"{ADMINISTRADORES}:(OI)(CI)F", "/C", "/Q"],
                           capture_output=True, creationflags=SIN_VENTANA, timeout=60)
        if r.returncode != 0:
            print(f"No se pudieron fijar los permisos de la carpeta de datos: {r.stderr or r.stdout!r}")
            return False
        # Lo que ya estaba adentro pasa a heredar de la carpeta (sin los permisos de Usuarios)
        subprocess.run(["icacls", str(carpeta / "*"), "/reset", "/T", "/C", "/Q"],
                       capture_output=True, creationflags=SIN_VENTANA, timeout=120)
        return True
    except (OSError, subprocess.SubprocessError) as e:
        print(f"No se pudieron fijar los permisos de la carpeta de datos: {e}")
        return False


def preparar_carpetas(instalado: bool, servidor: bool = False) -> Path:
    """Carpeta de datos y variables que lee la app. Devuelve la carpeta de datos."""
    if servidor:
        # Modo servidor: lo arranca Windows al encender, con la cuenta del sistema y sin nadie conectado.
        # Los datos van en ProgramData (no dependen de ningún usuario) y no hay pantalla para avisos.
        datos = Path(os.environ.get("INVENTARIO_DATOS") or
                     Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "InventarioGVA" / "datos")
        datos.mkdir(parents=True, exist_ok=True)
        # Antes de leer nada de la carpeta: que nadie más que el sistema y los administradores pueda escribir ahí
        proteger_carpeta(datos.parent if datos.parent.name == "InventarioGVA" else datos)
        os.environ.setdefault("INVENTARIO_DB", str(datos / "inventario.db"))
        os.environ.setdefault("INVENTARIO_CORREO", str(datos / "correo.json"))
        # Otra carpeta para las copias (un disco de red, por ejemplo): se escribe en datos\respaldos.txt
        otra = datos / "respaldos.txt"
        destino = otra.read_text(encoding="utf-8").strip() if otra.exists() else ""
        os.environ.setdefault("INVENTARIO_RESPALDOS", destino or str(datos / "respaldos"))
        os.environ["INVENTARIO_LICENCIA"] = "1"
        os.environ["INVENTARIO_SIN_AVISOS"] = "1"
        os.environ.setdefault("INVENTARIO_NOMBRE_RED", "inventario")
        return datos
    if instalado:
        datos = Path(os.environ["LOCALAPPDATA"]) / "InventarioGVA" / "datos"
        datos.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("INVENTARIO_DB", str(datos / "inventario.db"))
        os.environ.setdefault("INVENTARIO_CORREO", str(datos / "correo.json"))
        onedrive = os.environ.get("OneDrive")
        respaldos = (Path(onedrive) / "Respaldos Inventario GVA") if onedrive and Path(onedrive).is_dir() else datos / "respaldos"
        os.environ.setdefault("INVENTARIO_RESPALDOS", str(respaldos))
        os.environ["INVENTARIO_LICENCIA"] = "1"
        os.environ.setdefault("INVENTARIO_NOMBRE_RED", "inventario")
        return datos
    return Path(os.environ["INVENTARIO_DB"]).parent if os.environ.get("INVENTARIO_DB") else AQUI


def ip_local() -> str:
    """IP de esta PC en la red (la misma que usan los celulares); si no hay red, localhost."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))   # no envía nada: solo elige la tarjeta de red
            ip = s.getsockname()[0]
            return "localhost" if ip.startswith(("127.", "169.254.")) else ip
    except OSError:
        return "localhost"


REGLA_NOMBRE = "Inventario GVA (nombre en la red)"


def permitir_nombre_red():
    """Modo servidor (corre como sistema): abre en el firewall el puerto de nombres (UDP 5353) para este
    Python, para que los celulares encuentren inventario.local. Solo redes privadas y de dominio.
    Las instalaciones que se actualizan a distancia no tenían esta regla: se crea al arrancar."""
    sin_ventana = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={REGLA_NOMBRE}"],
                           capture_output=True, creationflags=sin_ventana)
        if r.returncode == 0:
            return
        subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={REGLA_NOMBRE}", "dir=in",
                        "action=allow", "protocol=UDP", "localport=5353", f"program={sys.executable}",
                        "profile=private,domain"], capture_output=True, creationflags=sin_ventana)
    except OSError as e:
        print(f"No se pudo abrir el nombre en la red en el firewall: {e}")


def direccion(puerto: int) -> str:
    return f"http://{ip_local()}:{puerto}"


def en_uso(puerto: int, host: str = "127.0.0.1") -> bool:
    """¿Alguien responde en ese puerto?"""
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, puerto)) == 0


def puerto_libre(puerto: int) -> bool:
    """¿Se puede abrir el inventario en ese puerto para toda la red?"""
    with socket.socket() as s:
        try:
            s.bind(("0.0.0.0", puerto))
            return True
        except OSError:
            return False


def pid_guardado(datos: Path) -> int:
    archivo = datos / "servidor.pid"
    try:
        return int(archivo.read_text().strip() or 0) if archivo.exists() else 0
    except ValueError:
        return 0


def es_python(pid: int) -> bool:
    """Que el número de proceso guardado siga siendo nuestro Python (y no otro programa)."""
    # Sin text=True: Windows responde en su idioma y con tildes ("INFORMACIÓN"), que no siempre son UTF-8
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return b"python" in (r.stdout or b"").lower()


def detener(datos: Path, puerto: int):
    archivo = datos / "servidor.pid"
    pid = pid_guardado(datos)
    # Se detiene aunque todavía esté arrancando (el puerto aún no responde)
    if not pid or not es_python(pid):
        archivo.unlink(missing_ok=True)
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
    # Con la dirección de red (como los celulares): "localhost" podría ser otro programa en el mismo puerto
    host = ip_local()
    for _ in range(240):
        if en_uso(puerto, "127.0.0.1" if host == "localhost" else host):
            abrir_app(direccion(puerto))
            return
        time.sleep(0.5)


def arrancar(datos: Path, puerto: int, navegador: bool):
    pid = pid_guardado(datos)
    if pid and pid != os.getpid() and es_python(pid):
        # Ya está funcionando: solo se abre la app
        if navegador:
            abrir_app(direccion(puerto))
        return
    if not puerto_libre(puerto):
        mensaje(f"No se puede abrir el inventario: otro programa usa el puerto {puerto} en esta PC.\n\n"
                "Cierra ese programa (o reinicia la PC) y vuelve a intentarlo.", error=True)
        return

    # Sin consola, lo que la app escribe va a servidor.log (se empieza de nuevo si crece mucho)
    log = datos / "servidor.log"
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(datos / "servidor.anterior.log")
    salida = ConHora(open(log, "a", encoding="utf-8", buffering=1))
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
    a.add_argument("--servidor", action="store_true")
    a.add_argument("--sin-navegador", action="store_true")
    a.add_argument("--detener", action="store_true")
    a.add_argument("--puerto", type=int)
    args = a.parse_args()
    datos = preparar_carpetas(args.instalado, args.servidor)
    try:
        archivo_puerto = datos / "puerto.txt"
        puerto = args.puerto or (int(archivo_puerto.read_text().strip()) if archivo_puerto.exists() else 8000)
        if args.detener:
            detener(datos, puerto)
        else:
            if args.servidor:
                permitir_nombre_red()
            arrancar(datos, puerto, not (args.sin_navegador or args.servidor))
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        # Sin consola, un error inesperado no se vería: queda en servidor.log y se avisa
        import traceback
        with open(datos / "servidor.log", "a", encoding="utf-8") as log:
            log.write(f"\n--- {time.strftime('%d/%m/%Y %H:%M:%S')} el arrancador falló ---\n{traceback.format_exc()}")
        mensaje(f"El inventario no pudo arrancar. El detalle quedó en:\n{datos / 'servidor.log'}", error=True)
        sys.exit(1)
