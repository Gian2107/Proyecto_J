"""Reporte de estado al proveedor: solo datos técnicos y de uso, con permiso del cliente."""
import io
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from base import PruebaBase, main
import correo
from test_correo import CONFIG, ENVIADOS, ServidorFalso


class TestReporteEstado(PruebaBase):
    def setUp(self):
        super().setUp()
        correo.guardar({})
        ENVIADOS.clear()
        parche = mock.patch.object(correo.smtplib, "SMTP", ServidorFalso)
        parche.start()
        self.addCleanup(parche.stop)

    def configurar_correo(self):
        r = self.admin.put("/correo", json=CONFIG)
        self.assertEqual(r.status_code, 200, r.text)

    def activar(self, estado=200, **cambios):
        r = self.admin.put("/reporte-estado", json={"activo": True, "destino": "soporte@gva.pe",
                                                    "frecuencia": "semanal", **cambios})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_no_lleva_datos_del_negocio(self):
        a = self.crear_producto(codigo="SECRETO-1", nombre="Fórmula secreta", minimo=10)
        self.mover(a, 7)
        vista = self.admin.get("/reporte-estado").json()["vista"]
        texto = str(vista)
        self.assertNotIn("Fórmula secreta", texto)
        self.assertNotIn("SECRETO-1", texto)
        filas = {etq: valor for _t, filas in vista["secciones"] for etq, valor, _a in filas}
        self.assertEqual(filas["Movimientos registrados"], "1 (1 entradas, 0 salidas)")
        self.assertEqual(filas["Productos bajo el mínimo / agotados"], "1 / 0")
        self.assertEqual(filas["Productos activos"], 1)

    def test_validaciones_y_permisos(self):
        self.assertIn("Avisos por correo", self.activar(400)["detail"])        # primero el correo que envía
        self.configurar_correo()
        self.activar(400, destino="no-es-correo")
        self.activar(400, destino="")
        self.activar(400, frecuencia="mensual")
        self.assertTrue(self.activar()["activo"])
        self.assertEqual(self.op.get("/reporte-estado").status_code, 403)
        self.assertEqual(self.op.put("/reporte-estado", json={"activo": False}).status_code, 403)
        self.assertIn("Activó el reporte de estado", self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_enviar_ahora(self):
        self.configurar_correo()
        self.activar()
        r = self.admin.post("/reporte-estado/enviar")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNotNone(r.json()["ultimo"])
        mensaje = ENVIADOS[-1]
        self.assertEqual(mensaje["To"], "soporte@gva.pe")                    # solo al proveedor, no a los avisos
        self.assertIn("Reporte de estado", mensaje["Subject"])
        self.assertIn("No incluye productos, cantidades ni precios", mensaje.get_body(("plain",)).get_content())

    def test_cuando_toca_enviarlo(self):
        ahora = datetime(2026, 11, 20, 9, 0)
        base = {**correo.leer(), "reporte_activo": True, "reporte_destino": "soporte@gva.pe", "reporte_frecuencia": "semanal"}
        self.assertTrue(main.toca_reporte({**base, "reporte_ultimo": None}, ahora))
        hace = lambda **t: (ahora - timedelta(**t)).isoformat()
        self.assertFalse(main.toca_reporte({**base, "reporte_ultimo": hace(days=3)}, ahora))
        self.assertTrue(main.toca_reporte({**base, "reporte_ultimo": hace(days=7)}, ahora))
        self.assertTrue(main.toca_reporte({**base, "reporte_frecuencia": "diaria", "reporte_ultimo": hace(hours=23, minutes=30)}, ahora))
        self.assertFalse(main.toca_reporte({**base, "reporte_activo": False}, ahora))

    def test_envio_automatico(self):
        self.configurar_correo()
        self.activar()
        main.enviar_reporte_si_toca()
        main.enviar_reporte_si_toca()            # la segunda vez ya no toca (se envió hace un momento)
        self.assertEqual(sum(1 for m in ENVIADOS if "Reporte de estado" in m["Subject"]), 1)


class TestErroresDelRegistro(unittest.TestCase):
    """Los «Errores recientes» del reporte: solo los del período, sin el ruido de pedidos inválidos."""

    def errores(self, texto, desde=datetime(2026, 11, 28)):
        with tempfile.TemporaryDirectory() as carpeta:
            log = Path(carpeta) / "servidor.log"
            log.write_text(texto, encoding="utf-8")
            return main.errores_recientes(desde, log=log)

    def test_solo_los_del_periodo(self):
        texto = ("\n--- 23/11/2026 22:03:19 arranca el inventario en el puerto 8000 ---\n"
                 "No se pudo enviar el aviso por correo: viejo\n"
                 "[29/11/2026 10:15] No se pudo enviar el aviso por correo: nuevo\n")
        self.assertEqual(self.errores(texto), ["No se pudo enviar el aviso de stock por correo: nuevo."])

    def test_registro_viejo_usa_la_hora_del_arranque(self):
        texto = ("\n--- 29/11/2026 00:00:02 arranca el inventario en el puerto 8000 ---\n"
                 "Nombre en la red: [WinError 10022] Se ha proporcionado un argumento no válido\n")
        self.assertEqual(len(self.errores(texto)), 1)
        self.assertEqual(self.errores(texto, desde=datetime(2026, 11, 30)), [])

    def test_sin_el_ruido_de_pedidos_invalidos(self):
        traza = ("[29/11/2026 10:00] Invalid HTTP request received.\n"
                 "[29/11/2026 10:00] Exception in callback _ProactorReadPipeTransport._loop_reading()\n"
                 "[29/11/2026 10:00] Traceback (most recent call last):\n"
                 "[29/11/2026 10:00]     raise LocalProtocolError(\n"
                 "[29/11/2026 10:00] h11._util.LocalProtocolError: can't handle event type Response\n")
        self.assertEqual(self.errores(traza * 5), [])

    def test_repetidos_salen_una_vez(self):
        texto = ("[29/11/2026 10:00] No se pudo hacer el respaldo: [WinError 112] No hay espacio suficiente en el disco\n" * 3
                 + "[29/11/2026 11:00] Nombre en la red: [WinError 10022] Se ha proporcionado un argumento no válido\n")
        self.assertEqual(self.errores(texto), [
            "No se pudo guardar la copia de seguridad diaria: el disco está lleno. Pasó 3 veces.",
            "El nombre inventario.local dejó de responder un momento: la PC estaba sin conexión a la red en ese momento; "
            "se recupera sola."])

    def test_reconoce_la_marca_del_registro_por_niveles(self):
        texto = ("[29/11/2026 10:00] ERROR: No se pudo hacer el respaldo: [WinError 112] No hay espacio\n"
                 "[29/11/2026 10:01] AVISO: Nombre en la red: [WinError 10022] argumento no válido\n"
                 "[29/11/2026 10:02] Respaldo guardado en C:\\copias\\inventario.db\n")
        self.assertEqual(self.errores(texto), [
            "No se pudo guardar la copia de seguridad diaria: el disco está lleno.",
            "El nombre inventario.local dejó de responder un momento: la PC estaba sin conexión a la red en ese momento; "
            "se recupera sola."])

    def test_el_registro_escribe_con_la_marca(self):
        import contextlib
        from registro import log
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            log.info("Respaldo guardado")
            log.warning("Algo raro")
            log.error("No se pudo hacer el respaldo: x")
        self.assertEqual(salida.getvalue().splitlines(),
                         ["Respaldo guardado", "AVISO: Algo raro", "ERROR: No se pudo hacer el respaldo: x"])

    def test_en_palabras_sin_codigos(self):
        casos = {
            "No se pudo hacer la copia externa: [WinError 3] El sistema no puede encontrar la ruta especificada: 'E:\\\\Copias'":
                "No se pudo guardar la copia fuera del equipo (USB, otro disco u otra PC): no se encontró la carpeta "
                "(puede ser un USB desconectado o una carpeta de red apagada).",
            "No se pudo enviar el aviso por correo: El correo o la contraseña de aplicación no son correctos":
                "No se pudo enviar el aviso de stock por correo: el correo o la contraseña de aplicación no son correctos.",
            "No se pudo enviar el reporte de estado: El servidor de correo rechazó el envío: (550, b'5.7.1 blocked')":
                "No se pudo enviar el reporte de estado al proveedor: el servidor de correo rechazó el envío.",
            "sqlite3.OperationalError: database is locked":
                "Ocurrió un error inesperado en la app: la base de datos estaba ocupada en ese momento. "
                "El detalle técnico quedó en servidor.log, para soporte.",
            "KeyError: 'almacen_id'":
                "Ocurrió un error inesperado en la app. El detalle técnico quedó en servidor.log, para soporte.",
        }
        for linea, esperado in casos.items():
            with self.subTest(linea=linea):
                self.assertEqual(main.en_palabras(linea), esperado)
                self.assertNotRegex(main.en_palabras(linea), r"WinError|Errno|\d{3}|_")


class TestRegistroConHora(unittest.TestCase):
    def test_cada_linea_lleva_fecha_y_hora(self):
        import arrancar
        archivo = io.StringIO()
        salida = arrancar.ConHora(archivo)
        print("Invalid HTTP request received.", file=salida)
        salida.write("dos\nlíneas\n\n")
        lineas = archivo.getvalue().splitlines()
        self.assertEqual(len(lineas), 4)
        for l in lineas[:3]:
            self.assertRegex(l, r"^\[\d{2}/\d{2}/\d{4} \d{2}:\d{2}\] ")
        self.assertEqual(lineas[3], "")                         # una línea vacía queda vacía
