"""Termina una actualización. Lo lanza la app (actualizacion.py) y corre aparte, sin ventana.

1. Espera a que el inventario se apague.
2. Cambia las carpetas: app -> app.anterior, app.nueva -> app.
3. Vuelve a abrir el inventario (en modo servidor, con la tarea de Windows).
4. Comprueba que responda con la versión nueva. Si en 2 minutos no lo hace, vuelve a la anterior.

Solo usa la biblioteca estándar: no depende de la app que está cambiando.
Todo queda anotado en datos/actualizacion.log y el resultado en datos/actualizacion.json.
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TAREA = "Inventario GVA"


class Actualizador:
    def __init__(self, raiz: Path, datos: Path, puerto: int, version: str, anterior: str, arranque: list[str],
                 nombre: str = "", nombre_anterior: str = ""):
        self.raiz, self.datos, self.puerto = raiz, datos, puerto
        self.version, self.anterior, self.arranque = version, anterior, arranque
        self.nombre, self.nombre_anterior = nombre, nombre_anterior

    # ---------- Anotar ----------
    def log(self, texto: str) -> None:
        with open(self.datos / "actualizacion.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%d/%m/%Y %H:%M:%S} {texto}\n")

    def resultado(self, resultado: str, detalle: str = "") -> None:
        (self.datos / "actualizacion.json").write_text(json.dumps({
            "resultado": resultado, "version": self.version, "anterior": self.anterior,
            "nombre": self.nombre, "nombre_anterior": self.nombre_anterior,
            "fecha": datetime.now().strftime("%d/%m/%Y %H:%M"), "detalle": detalle}, ensure_ascii=False), encoding="utf-8")

    # ---------- Procesos ----------
    def vivo(self, pid: int) -> bool:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                           creationflags=SIN_VENTANA)
        return f'"{pid}"'.encode() in (r.stdout or b"")

    def es_python(self, pid: int) -> bool:
        """El proceso existe y es Python (el inventario). Así un número cambiado en servidor.pid no cierra otro programa."""
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                           creationflags=SIN_VENTANA)
        salida = (r.stdout or b"").lower()
        return f'"{pid}"'.encode() in salida and b"python" in salida

    def esperar_que_termine(self, pid: int, segundos: int = 30) -> None:
        for _ in range(segundos * 2):
            if not self.vivo(pid):
                return
            time.sleep(0.5)
        self.log(f"El inventario (proceso {pid}) no se apagó solo: se cierra a la fuerza")
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=SIN_VENTANA)
        time.sleep(2)

    def apagar_actual(self) -> None:
        archivo = self.datos / "servidor.pid"
        try:
            pid = int(archivo.read_text().strip())
        except (OSError, ValueError):
            return
        if self.es_python(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=SIN_VENTANA)
            time.sleep(2)
        elif self.vivo(pid):
            self.log(f"servidor.pid apunta al proceso {pid}, que no es el inventario: no se cierra")
        archivo.unlink(missing_ok=True)

    def abrir(self) -> None:
        if "--servidor" in self.arranque:
            r = subprocess.run(["schtasks", "/Run", "/TN", TAREA], capture_output=True, creationflags=SIN_VENTANA)
            if r.returncode == 0:
                self.log("Se pidió a Windows que arranque la tarea del modo servidor")
                return
            self.log("No se pudo arrancar la tarea; se abre directamente")
        argumentos = [a for a in self.arranque if a != "--sin-navegador"] + ["--sin-navegador"]
        subprocess.Popen([str(self.raiz / "python" / "pythonw.exe"), "-E", "-s", str(self.raiz / "app" / "arrancar.py"),
                          *argumentos], cwd=str(self.raiz), creationflags=subprocess.DETACHED_PROCESS, close_fds=True)

    def responde_con(self, version: str, segundos: int = 120) -> bool:
        url = f"http://127.0.0.1:{self.puerto}/version"
        limite = time.monotonic() + segundos   # por reloj: en Windows cada conexión rechazada ya tarda ~2 s
        while time.monotonic() < limite:
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    if json.loads(r.read()).get("version") == version:
                        return True
            except (OSError, ValueError):
                pass
            time.sleep(2)
        return False

    # ---------- Carpetas ----------
    def mover(self, origen: Path, destino: Path) -> None:
        """Windows a veces tiene un archivo abierto un momento (antivirus, indexador): se reintenta."""
        for intento in range(20):
            try:
                origen.rename(destino)
                return
            except PermissionError:
                if intento == 19:
                    raise
                time.sleep(1)

    def cambiar(self) -> None:
        app, anterior, nueva = self.raiz / "app", self.raiz / "app.anterior", self.raiz / "app.nueva"
        if not nueva.is_dir():
            raise RuntimeError("No está la carpeta app.nueva")
        shutil.rmtree(anterior, ignore_errors=True)
        self.mover(app, anterior)
        try:
            self.mover(nueva, app)
        except Exception:
            self.mover(anterior, app)
            raise

    def deshacer(self) -> None:
        app, anterior, fallida = self.raiz / "app", self.raiz / "app.anterior", self.raiz / "app.fallida"
        shutil.rmtree(fallida, ignore_errors=True)
        self.mover(app, fallida)
        self.mover(anterior, app)

    # ---------- Todo junto ----------
    def ejecutar(self, pid: int) -> bool:
        self.log(f"Actualización {self.anterior} -> {self.version}: esperando que el inventario se apague")
        self.esperar_que_termine(pid)
        try:
            self.cambiar()
        except Exception as e:
            self.log(f"No se pudieron cambiar las carpetas: {e!r}. Sigue la versión {self.anterior}")
            self.resultado("error", f"No se pudo cambiar el programa ({e}). Sigue la versión anterior.")
            self.abrir()
            return False
        self.log("Carpetas cambiadas; abriendo la versión nueva")
        self.abrir()
        if self.responde_con(self.version):
            self.log("La versión nueva responde: actualización terminada")
            self.resultado("ok")
            return True
        self.log("La versión nueva no respondió en 2 minutos: se vuelve a la anterior")
        self.apagar_actual()
        try:
            self.deshacer()
        except Exception as e:
            self.log(f"No se pudo volver a la versión anterior: {e!r}")
            self.resultado("error", f"La versión nueva no arrancó y no se pudo volver a la anterior ({e}). Llama a tu proveedor.")
            return False
        self.abrir()
        ok = self.responde_con(self.anterior, 90)
        self.log("Volvió la versión anterior" if ok else "La versión anterior tampoco responde todavía")
        self.resultado("error", "La versión nueva no arrancó; se volvió automáticamente a la anterior. "
                                "Los detalles quedaron en actualizacion.log y servidor.log.")
        return False


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--raiz", required=True)
    a.add_argument("--datos", required=True)
    a.add_argument("--puerto", type=int, default=8000)
    a.add_argument("--pid", type=int, required=True)
    a.add_argument("--version", required=True)
    a.add_argument("--anterior", default="")
    a.add_argument("--arranque", default="[]")
    a.add_argument("--nombre", default="")
    a.add_argument("--nombre-anterior", default="")
    args = a.parse_args()
    act = Actualizador(Path(args.raiz), Path(args.datos), args.puerto, args.version, args.anterior,
                       json.loads(args.arranque), args.nombre, args.nombre_anterior)
    try:
        sys.exit(0 if act.ejecutar(args.pid) else 1)
    except Exception as e:   # nunca debe quedar sin anotar
        act.log(f"Error inesperado: {e!r}")
        act.resultado("error", f"Error inesperado al actualizar: {e}")
        sys.exit(1)
