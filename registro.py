"""Registro del servidor (servidor.log) con niveles, en vez de print().

    from registro import log
    log.info("Respaldo guardado en …")            → «Respaldo guardado en …»
    log.warning("Nombre en la red: …")             → «AVISO: Nombre en la red: …»
    log.error("No se pudo hacer el respaldo: …")   → «ERROR: No se pudo hacer el respaldo: …»

arrancar.py manda la salida a servidor.log con la fecha y hora de cada línea; el reporte al proveedor
reconoce los errores por la marca «ERROR:» (y los explica en palabras).
"""
import logging
import sys

MARCAS = {logging.WARNING: "AVISO: ", logging.ERROR: "ERROR: ", logging.CRITICAL: "ERROR: "}


class _ASalida(logging.Handler):
    """Escribe en la salida que haya en ese momento (arrancar.py la cambia por servidor.log)."""

    def emit(self, registro: logging.LogRecord) -> None:
        try:
            sys.stdout.write(MARCAS.get(registro.levelno, "") + self.format(registro) + "\n")
            sys.stdout.flush()
        except Exception:
            self.handleError(registro)


log = logging.getLogger("inventario")
if not log.handlers:
    log.addHandler(_ASalida())
    log.setLevel(logging.INFO)
    log.propagate = False
