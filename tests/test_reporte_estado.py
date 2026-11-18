"""Reporte de estado al proveedor: solo datos técnicos y de uso, con permiso del cliente."""
from datetime import datetime, timedelta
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
