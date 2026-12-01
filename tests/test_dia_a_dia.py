"""Lo que pidió la prueba «como un cliente con experiencia» (noviembre 2026): documento, cliente, precio
de cada venta y movimientos con fecha pasada."""
from datetime import date, timedelta

from base import PruebaBase


class TestDocumentoYCliente(PruebaBase):
    def setUp(self):
        super().setUp()
        r = self.admin.post("/productos", json={"codigo": "LAVA", "nombre": "Lavavajilla", "tipo": "terminado",
                                                "unidad": "pote", "precio": 6.5})
        self.lava = r.json()["id"]
        self.mover(self.lava, 100, "producción terminada")

    def registrar(self, quien=None, **datos):
        r = (quien or self.admin).post(f"/productos/{self.lava}/movimientos", json=datos)
        self.assertEqual(r.status_code, 200, r.text)
        return self.movimientos(quien)[0]

    def test_se_guardan_y_se_ven_en_el_historial(self):
        m = self.registrar(cantidad=-10, motivo="venta", documento="  T001-0004521 ", cliente="Bodega  Don Pepe")
        self.assertEqual((m["documento"], m["cliente"]), ("T001-0004521", "Bodega Don Pepe"))

    def test_precio_de_esta_venta(self):
        m = self.registrar(cantidad=-10, motivo="venta", precio_unitario=6.0)          # con descuento
        self.assertEqual(m["precio_unitario"], 6.0)
        self.assertEqual(self.admin.get("/reportes/resumen").json()["dinero"]["ventas"], 60)
        # El operario no puede cambiar el precio: se usa el del producto
        self.registrar(quien=self.op, cantidad=-1, motivo="venta", precio_unitario=1)
        self.assertEqual(self.movimientos()[0]["precio_unitario"], 6.5)


class TestFechaPasada(PruebaBase):
    def setUp(self):
        super().setUp()
        self.p = self.crear_producto()
        self.mover(self.p, 50)

    def test_se_registra_con_la_fecha_del_dia_que_paso(self):
        ayer = date.today() - timedelta(days=1)
        r = self.op.post(f"/productos/{self.p}/movimientos",
                         json={"cantidad": -5, "motivo": "consumo en producción", "fecha": ayer.isoformat()})
        self.assertEqual(r.status_code, 200, r.text)
        m = self.movimientos()[0] if self.movimientos()[0]["cantidad"] == -5 else self.movimientos()[1]
        self.assertTrue(m["fecha"].startswith(ayer.strftime("%d/%m/%Y")))
        self.assertIsNotNone(m["registrado"])                                         # y cuándo se anotó de verdad
        self.assertEqual(self.stock(self.p), 45)

    def test_no_en_el_futuro_ni_muy_atras(self):
        for dia, texto in ((date.today() + timedelta(days=1), "posterior a hoy"),
                           (date.today() - timedelta(days=200), "días atrás")):
            r = self.admin.post(f"/productos/{self.p}/movimientos",
                                json={"cantidad": 1, "motivo": "compra", "fecha": dia.isoformat()})
            self.assertEqual(r.status_code, 400)
            self.assertIn(texto, r.json()["detail"])

    def test_hoy_no_marca_registrado(self):
        self.mover(self.p, 1)
        self.assertIsNone(self.movimientos()[0]["registrado"])

    def test_la_produccion_y_sus_insumos_llevan_la_misma_fecha(self):
        pt = self.crear_producto("PT", "Terminado", tipo="terminado")
        self.admin.put(f"/productos/{pt}/receta", json={"rinde": 1, "insumos": [{"insumo_id": self.p, "cantidad": 1}]})
        hace3 = date.today() - timedelta(days=3)
        r = self.admin.post(f"/productos/{pt}/movimientos",
                            json={"cantidad": 2, "motivo": "producción terminada", "fecha": hace3.isoformat()})
        self.assertEqual(r.status_code, 200, r.text)
        fechas = {m["producto"]: m["fecha"][:10] for m in self.movimientos() if m["fecha"].startswith(hace3.strftime("%d/%m/%Y"))}
        self.assertEqual(set(fechas), {"Terminado", "Harina"})
