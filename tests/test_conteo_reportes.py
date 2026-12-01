"""Conteo físico y reportes."""
from base import PruebaBase


class TestConteo(PruebaBase):
    def setUp(self):
        super().setUp()
        self.a = self.crear_producto(codigo="A", nombre="Harina")
        self.b = self.crear_producto(codigo="B", nombre="Azucar")
        self.mover(self.a, 20)
        self.mover(self.b, 10)

    def contar(self, *lineas, nota=""):
        return self.admin.post("/conteo", json={
            "lineas": [{"producto_id": p, "contado": c, "esperado": e} for p, c, e in lineas], "nota": nota})

    def test_aplica_solo_las_diferencias(self):
        r = self.contar((self.a, 18, 20), (self.b, 10, 10), nota="fin de mes")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()["contados"], r.json()["ajustados"]), (2, 1))
        self.assertEqual((self.stock(self.a), self.stock(self.b)), (18, 10))
        m = self.movimientos()[0]
        self.assertEqual((m["cantidad"], m["motivo"]), (-2, "ajuste por conteo físico: fin de mes"))

    def test_no_ajusta_si_hubo_movimientos_mientras_se_contaba(self):
        self.mover(self.b, -3, "venta", cliente=self.op)
        r = self.contar((self.a, 18, 20), (self.b, 9, 10))
        self.assertEqual(r.status_code, 409)
        self.assertEqual([c["nombre"] for c in r.json()["detail"]["cambios"]], ["Azucar"])
        self.assertEqual((self.stock(self.a), self.stock(self.b)), (20, 7))   # nada se tocó

    def test_validaciones(self):
        self.assertEqual(self.contar().status_code, 400)
        self.assertEqual(self.contar((self.a, -1, 20)).status_code, 400)
        self.assertEqual(self.contar((self.a, 1, 20), (self.a, 2, 20)).status_code, 400)

    def test_ajuste_se_puede_anular(self):
        self.contar((self.a, 18, 20))
        ajuste = self.movimientos()[0]["id"]
        r = self.admin.post(f"/movimientos/{ajuste}/anular", json={"motivo": "Cantidad equivocada"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.stock(self.a), 20)


class TestReportes(PruebaBase):
    def test_stock_bajo_ordena_agotados_primero(self):
        a = self.crear_producto(codigo="A", nombre="Harina", minimo=10)
        b = self.crear_producto(codigo="B", nombre="Azucar", minimo=5)
        c = self.crear_producto(codigo="C", nombre="Sal", minimo=2, tipo="terminado")
        self.mover(a, 8)
        self.mover(c, 50, "producción terminada")
        self.mover(b, 3)
        self.mover(b, -3, "consumo en producción")          # se acabó (uno sin movimientos sería «nuevo», no agotado)
        r = self.admin.get("/reportes/stock-bajo").json()
        self.assertEqual((r["agotados"], r["bajos"]), (1, 1))
        self.assertEqual([p["codigo"] for p in r["productos"]], ["B", "A"])
        self.assertEqual(r["productos"][1]["faltante"], 2)
        solo_insumos = self.admin.get("/reportes/stock-bajo?tipo=terminado").json()["productos"]
        self.assertEqual(solo_insumos, [])
        self.assertEqual(self.stock(b), 0)

    def test_resumen(self):
        a = self.crear_producto()
        self.mover(a, 10)
        self.mover(a, -2, "venta")
        r = self.admin.get("/reportes/resumen?dias=7").json()
        self.assertEqual(len(r["por_dia"]), 7)
        self.assertEqual(r["hoy"], {"entradas": 1, "salidas": 1})
        self.assertEqual(r["activos"][0]["movimientos"], 2)
