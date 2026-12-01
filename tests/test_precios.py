"""Costos, precios y valor del inventario."""
from base import PruebaBase, SessionLocal
from models import Movimiento


class TestPrecios(PruebaBase):
    def setUp(self):
        super().setUp()
        r = self.admin.post("/productos", json={"codigo": "A", "nombre": "Harina", "unidad": "kg",
                                                "stock_minimo": 10, "costo": 2.5})
        self.harina = r.json()["id"]
        r = self.admin.post("/productos", json={"codigo": "PT", "nombre": "Pan", "tipo": "terminado",
                                                "stock_minimo": 0, "costo": 0.4, "precio": 1})
        self.pan = r.json()["id"]

    def compra(self, producto, cantidad, costo=None, cliente=None):
        datos = {"cantidad": cantidad, "motivo": "compra"}
        if costo is not None:
            datos["costo_unitario"] = costo
        r = (cliente or self.admin).post(f"/productos/{producto}/movimientos", json=datos)
        self.assertEqual(r.status_code, 200, r.text)

    def test_valor_del_inventario(self):
        self.compra(self.harina, 8)                       # 8 kg a S/ 2.50
        p = self.producto(self.harina)
        self.assertEqual((p["costo"], p["valor"]), (2.5, 20))

    def test_compra_actualiza_el_costo_a_la_ultima(self):
        self.compra(self.harina, 10, costo=3)
        self.assertEqual(self.producto(self.harina)["costo"], 3)
        self.compra(self.harina, 10, costo=2.8)
        self.assertEqual(self.producto(self.harina)["costo"], 2.8)
        # Cada movimiento conserva el costo con el que se compró
        valores = [m["valor"] for m in self.movimientos()]
        self.assertEqual(valores, [28, 30])

    def test_operario_no_cambia_costos_ni_ve_montos(self):
        self.compra(self.harina, 5, costo=99, cliente=self.op)
        self.assertEqual(self.producto(self.harina)["costo"], 2.5)
        p = next(x for x in self.op.get("/productos").json() if x["id"] == self.harina)
        self.assertNotIn("costo", p)
        self.assertNotIn("valor", self.movimientos(cliente=self.op)[0])
        self.assertNotIn("dinero", self.op.get("/reportes/resumen").json())
        self.assertNotIn("costo_reponer", self.op.get("/reportes/stock-bajo").json())

    def test_editar_sin_enviar_costo_lo_conserva(self):
        r = self.admin.put(f"/productos/{self.harina}", json={"codigo": "A", "nombre": "Harina fina",
                                                               "tipo": "insumo", "unidad": "kg"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.producto(self.harina)["costo"], 2.5)
        r = self.admin.put(f"/productos/{self.harina}", json={"codigo": "A", "nombre": "Harina", "tipo": "insumo",
                                                               "unidad": "kg", "costo": -1})
        self.assertEqual(r.status_code, 400)

    def test_resumen_de_dinero(self):
        self.compra(self.harina, 10, costo=3)             # compra S/ 30
        self.mover(self.pan, 50, "producción terminada")   # 50 panes a S/ 0.40 (lo terminado no se compra)
        self.mover(self.pan, -20, "venta")                 # 20 panes a S/ 1 = S/ 20 en ventas
        self.mover(self.harina, -2, "consumo en producción")
        dinero = self.admin.get("/reportes/resumen?dias=7").json()["dinero"]
        self.assertEqual(dinero["compras"], 30)
        self.assertEqual(dinero["ventas"], 20)
        self.assertEqual(dinero["valor_inventario"], 8 * 3 + 30 * 0.4)
        self.assertEqual(dinero["productos_sin_costo"], 0)

    def test_venta_conserva_el_precio_del_momento(self):
        self.mover(self.pan, 10, "producción terminada")
        self.mover(self.pan, -5, "venta")
        self.admin.put(f"/productos/{self.pan}", json={"codigo": "PT", "nombre": "Pan", "tipo": "terminado",
                                                        "precio": 2})
        self.assertEqual(self.admin.get("/reportes/resumen").json()["dinero"]["ventas"], 5)

    def test_un_producto_terminado_no_se_compra(self):
        r = self.admin.post(f"/productos/{self.pan}/movimientos", json={"cantidad": 5, "motivo": "compra"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("producto terminado", r.json()["detail"])

    def test_movimientos_antiguos_sin_costo_usan_el_actual(self):
        db = SessionLocal()
        db.add(Movimiento(producto_id=self.harina, cantidad=4, motivo="compra", usuario="Admin"))
        db.commit()
        self.assertEqual(self.movimientos()[0]["valor"], 10)
        self.assertEqual(self.admin.get("/reportes/resumen").json()["dinero"]["compras"], 10)

    def test_costo_de_reponer(self):
        self.compra(self.harina, 4)                        # faltan 6 kg a S/ 2.50
        r = self.admin.get("/reportes/stock-bajo").json()
        harina = next(p for p in r["productos"] if p["id"] == self.harina)
        self.assertEqual(harina["costo_reponer"], 15)
        self.assertEqual(r["costo_reponer"], 15)

    def test_validaciones(self):
        r = self.admin.post(f"/productos/{self.harina}/movimientos",
                            json={"cantidad": 1, "motivo": "compra", "costo_unitario": -5})
        self.assertEqual(r.status_code, 422)
        r = self.admin.post("/productos", json={"codigo": "Z", "nombre": "Z", "precio": 1e12})
        self.assertEqual(r.status_code, 422)
