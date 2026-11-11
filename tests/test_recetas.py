"""Recetas de producción: descuento de insumos, costo de producir y anulación en grupo."""
from base import PruebaBase


class TestRecetas(PruebaBase):
    def setUp(self):
        super().setUp()
        nuevo = lambda **d: self.admin.post("/productos", json=d).json()["id"]
        self.harina = nuevo(codigo="H", nombre="Harina", unidad="kg", costo=2.5)
        self.azucar = nuevo(codigo="A", nombre="Azucar", unidad="kg", costo=4)
        self.pan = nuevo(codigo="PT", nombre="Pan", tipo="terminado", precio=1)
        self.mover(self.harina, 30)
        self.mover(self.azucar, 5)
        # Una tanda rinde 50 panes y usa 10 kg de harina y 1 kg de azúcar
        self.receta(rinde=50, insumos=[(self.harina, 10), (self.azucar, 1)])

    def receta(self, rinde, insumos, estado=200, cliente=None):
        r = (cliente or self.admin).put(f"/productos/{self.pan}/receta", json={
            "rinde": rinde, "insumos": [{"insumo_id": i, "cantidad": c} for i, c in insumos]})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def producir(self, cantidad, estado=200, cliente=None, **extra):
        r = (cliente or self.admin).post(f"/productos/{self.pan}/movimientos",
                                         json={"cantidad": cantidad, "motivo": "producción terminada", **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_ver_receta_y_costo(self):
        r = self.admin.get(f"/productos/{self.pan}/receta").json()
        self.assertEqual(r["rinde"], 50)
        self.assertEqual({i["nombre"]: i["cantidad"] for i in r["insumos"]}, {"Harina": 10, "Azucar": 1})
        self.assertEqual(r["costo_tanda"], 29)                 # 10 × 2.5 + 1 × 4
        self.assertEqual(r["costo_unidad"], 0.58)              # 29 / 50
        self.assertTrue(self.producto(self.pan)["tiene_receta"])

    def test_produccion_descuenta_en_proporcion(self):
        r = self.producir(100)                                 # dos tandas
        self.assertEqual({c["nombre"]: c["cantidad"] for c in r["consumos"]}, {"Harina": 20, "Azucar": 2})
        self.assertEqual((self.stock(self.harina), self.stock(self.azucar), self.stock(self.pan)), (10, 3, 100))
        consumos = [m for m in self.movimientos() if m["origen_id"]]
        self.assertEqual(len(consumos), 2)
        self.assertTrue(all(m["motivo"] == "consumo en producción: 100 Pan" for m in consumos))

    def test_costo_del_producto_terminado(self):
        self.producir(50)
        p = self.producto(self.pan)
        self.assertEqual((p["costo"], p["valor"]), (0.58, 29))

    def test_si_falta_un_insumo_no_se_registra_nada(self):
        r = self.producir(300, estado=400)                     # 60 kg de harina, hay 30
        self.assertIn("Harina (necesitas 60 kg, hay 30)", r["detail"])
        self.assertIn("Azucar (necesitas 6 kg, hay 5)", r["detail"])
        self.assertEqual((self.stock(self.harina), self.stock(self.pan)), (30, 0))

    def test_producir_sin_descontar(self):
        self.producir(50, usar_receta=False)
        self.assertEqual((self.stock(self.harina), self.stock(self.pan)), (30, 50))

    def test_otros_motivos_no_usan_la_receta(self):
        self.mover(self.pan, 10, "ajuste")
        self.assertEqual(self.stock(self.harina), 30)

    def test_anular_la_produccion_devuelve_los_insumos(self):
        self.producir(50)
        produccion = next(m for m in self.movimientos() if m["motivo"] == "producción terminada")
        consumo = next(m for m in self.movimientos() if m["origen_id"])
        self.assertFalse(consumo["puede_anular"])
        r = self.admin.post(f"/movimientos/{consumo['id']}/anular", json={"motivo": "Cantidad equivocada"})
        self.assertEqual(r.status_code, 400)
        r = self.admin.post(f"/movimientos/{produccion['id']}/anular", json={"motivo": "Cantidad equivocada"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.stock(self.harina), self.stock(self.azucar), self.stock(self.pan)), (30, 5, 0))
        self.assertTrue(all(m["anulado"] for m in self.movimientos()
                            if m["id"] == produccion["id"] or m["origen_id"] == produccion["id"]))

    def test_operario_produce_pero_no_edita_recetas(self):
        self.producir(50, cliente=self.op)
        self.assertEqual(self.stock(self.harina), 20)
        self.receta(1, [(self.harina, 1)], estado=403, cliente=self.op)
        r = self.op.get(f"/productos/{self.pan}/receta").json()
        self.assertNotIn("costo_unidad", r)
        self.assertNotIn("costo", r["insumos"][0])

    def test_validaciones(self):
        self.receta(0, [(self.harina, 1)], estado=400)                          # rinde 0
        self.receta(10, [(self.harina, 1), (self.harina, 2)], estado=400)       # repetido
        self.receta(10, [(self.pan, 1)], estado=400)                             # él mismo
        self.receta(10, [(self.harina, 0)], estado=400)                          # cantidad 0
        self.receta(10, [(999, 1)], estado=400)                                  # no existe
        vacia = self.receta(10, [])                                              # quitar la receta
        self.assertEqual(vacia["insumos"], [])
        self.assertFalse(self.producto(self.pan)["tiene_receta"])

    def test_insumo_desactivado_frena_la_produccion(self):
        nuevo = self.admin.post("/productos", json={"codigo": "S", "nombre": "Sal", "unidad": "kg"}).json()["id"]
        self.receta(50, [(self.harina, 10), (nuevo, .1)])
        self.admin.post(f"/productos/{nuevo}/activo", json={"activo": False})
        r = self.producir(50, estado=400)
        self.assertIn("Sal, que está desactivado", r["detail"])
