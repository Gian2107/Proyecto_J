"""Lotes, vencimientos y trazabilidad."""
from datetime import date, timedelta

from base import PruebaBase

HOY = date.today()
dia = lambda n: (HOY + timedelta(days=n)).isoformat()


class TestLotes(PruebaBase):
    def setUp(self):
        super().setUp()
        self.hipo = self.crear_producto(codigo="INS-001", nombre="Hipoclorito", unidad="kg", minimo=10)
        self.lejia = self.crear_producto(codigo="PT-001", nombre="Lejía 1 L", unidad="unidad", tipo="terminado")
        self.activar(self.hipo)
        self.activar(self.lejia, vida_util=180)

    def activar(self, producto_id, vida_util=0, usa=True, estado=200):
        p = self.producto(producto_id)
        r = self.admin.put(f"/productos/{producto_id}", json={
            "codigo": p["codigo"], "nombre": p["nombre"], "tipo": p["tipo"], "unidad": p["unidad"],
            "stock_minimo": p["stock_minimo"], "usa_lotes": usa, "vida_util_dias": vida_util})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def mov(self, producto_id, cantidad, motivo="compra", estado=200, cliente=None, **extra):
        r = (cliente or self.admin).post(f"/productos/{producto_id}/movimientos",
                                         json={"cantidad": cantidad, "motivo": motivo, **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def lotes(self, producto_id):
        return self.admin.get(f"/productos/{producto_id}/lotes").json()

    def test_entradas_crean_o_suman_al_lote(self):
        self.assertIn("indica el lote", self.mov(self.hipo, 50, estado=400)["detail"])
        self.mov(self.hipo, 50, lote="qs-778", vencimiento=dia(90))
        self.mov(self.hipo, 30, lote="QS-778")                                  # mismo lote: se suma
        self.mov(self.hipo, 20, lote="QS-901", vencimiento=dia(40))
        r = self.mov(self.hipo, 5, lote="QS-778", vencimiento=dia(10), estado=400)  # otro vencimiento
        self.assertIn("ya existe y vence", r["detail"])
        lotes = self.lotes(self.hipo)["con_stock"]
        # Primero sale lo que vence antes
        self.assertEqual([(l["codigo"], l["stock"], l["dias"]) for l in lotes], [("QS-901", 20, 40), ("QS-778", 80, 90)])
        self.assertEqual(self.stock(self.hipo), 100)
        self.assertEqual(self.producto(self.hipo)["vencimiento"], dia(40))

    def test_salidas_eligen_lote(self):
        self.mov(self.hipo, 50, lote="A", vencimiento=dia(30))
        lote_a = self.lotes(self.hipo)["con_stock"][0]["id"]
        self.assertIn("elige de qué lote", self.mov(self.hipo, -5, "venta", estado=400)["detail"])
        r = self.mov(self.hipo, -60, "venta", estado=400, lote_id=lote_a)
        self.assertIn("hay 50 kg", r["detail"])                                  # no alcanza el total
        self.mov(self.hipo, 20, lote="B")
        r = self.mov(self.hipo, -60, "venta", estado=400, lote_id=lote_a)
        self.assertIn("El lote A solo tiene 50 kg", r["detail"])
        self.mov(self.hipo, -15, "venta", lote_id=lote_a, cliente=self.op)
        self.assertEqual(self.movimientos()[0]["lote"], "A")
        self.assertEqual([l["stock"] for l in self.lotes(self.hipo)["con_stock"]], [35, 20])

    def test_stock_de_antes_queda_sin_lote(self):
        sin = self.crear_producto(codigo="INS-009", nombre="Fragancia", unidad="L")
        self.mover(sin, 12)                                                      # antes de activar los lotes
        self.activar(sin)
        self.mov(sin, 5, lote="F1", vencimiento=dia(200))
        lotes = self.lotes(sin)["con_stock"]
        self.assertEqual([(l["id"], l["codigo"], l["stock"]) for l in lotes][0], (0, "Sin lote", 12))
        self.mov(sin, -12, "consumo en producción", lote_id=0)
        self.assertEqual([l["codigo"] for l in self.lotes(sin)["con_stock"]], ["F1"])
        # No se pueden apagar los lotes mientras haya stock en un lote
        self.assertIn("todavía hay stock", self.activar(sin, usa=False, estado=400)["detail"])

    def test_produccion_descuenta_lotes_y_queda_la_trazabilidad(self):
        self.mov(self.hipo, 10, lote="VIEJO", vencimiento=dia(5))
        self.mov(self.hipo, 50, lote="NUEVO", vencimiento=dia(120))
        r = self.admin.put(f"/productos/{self.lejia}/receta", json={"rinde": 10, "insumos": [
            {"insumo_id": self.hipo, "cantidad": 2.5}]})
        self.assertEqual(r.status_code, 200, r.text)
        sugerido = self.lotes(self.lejia)
        self.assertEqual(sugerido["sugerido"], "L" + HOY.strftime("%y%m%d"))
        self.assertEqual(sugerido["vencimiento_sugerido"], dia(180))
        # 60 lejías = 6 tandas = 15 kg: 10 del lote que vence antes y 5 del otro
        r = self.mov(self.lejia, 60, "producción terminada", lote=sugerido["sugerido"])
        self.assertEqual(r["lote"], sugerido["sugerido"])
        lotes_hipo = {l["codigo"]: l["stock"] for l in self.lotes(self.hipo)["con_stock"]}
        self.assertEqual(lotes_hipo, {"NUEVO": 45})
        lote_lejia = self.lotes(self.lejia)["con_stock"][0]
        self.assertEqual((lote_lejia["stock"], lote_lejia["vencimiento"]), (60, dia(180)))   # vida útil

        # Hacia atrás: qué lotes de insumos llevó la producción
        t = self.admin.get(f"/lotes/{lote_lejia['id']}").json()
        insumos = t["movimientos"][0]["insumos"]
        self.assertEqual(sorted((i["lote"], i["cantidad"]) for i in insumos), [("NUEVO", 5), ("VIEJO", 10)])
        # Hacia adelante: en qué producción se usó un lote de insumo
        viejo = next(i for i in insumos if i["lote"] == "VIEJO")["lote_id"]
        t = self.admin.get(f"/lotes/{viejo}").json()
        uso = next(m for m in t["movimientos"] if m["cantidad"] < 0)
        self.assertEqual((uso["produccion"]["producto"], uso["produccion"]["lote"]), ("Lejía 1 L", sugerido["sugerido"]))
        self.assertEqual(t["stock"], 0)
        # El siguiente lote del día lleva -2
        self.assertEqual(self.lotes(self.lejia)["sugerido"], sugerido["sugerido"] + "-2")

        # Anular la producción devuelve los insumos a sus lotes
        prod = next(m for m in self.movimientos() if m["motivo"] == "producción terminada")
        r = self.admin.post(f"/movimientos/{prod['id']}/anular", json={"motivo": "error de prueba"})
        self.assertEqual(r.status_code, 200, r.text)
        lotes_hipo = {l["codigo"]: l["stock"] for l in self.lotes(self.hipo)["con_stock"]}
        self.assertEqual(lotes_hipo, {"VIEJO": 10, "NUEVO": 50})

    def test_no_se_anula_una_entrada_cuyo_lote_ya_salio(self):
        self.mov(self.hipo, 20, lote="A")
        self.mov(self.hipo, 20, lote="B")
        lote_a = next(l["id"] for l in self.lotes(self.hipo)["con_stock"] if l["codigo"] == "A")
        self.mov(self.hipo, -15, "venta", lote_id=lote_a)
        entrada_a = next(m for m in self.movimientos() if m["lote"] == "A" and m["cantidad"] > 0)
        r = self.admin.post(f"/movimientos/{entrada_a['id']}/anular", json={"motivo": "me equivoqué"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("parte del lote A ya salió", r.json()["detail"])

    def test_vencimientos_y_conteo(self):
        self.mov(self.hipo, 10, lote="VENCIDO", vencimiento=dia(-3))
        self.mov(self.hipo, 10, lote="PRONTO", vencimiento=dia(12))
        self.mov(self.hipo, 10, lote="LEJOS", vencimiento=dia(300))
        r = self.op.get("/lotes/vencimientos").json()
        self.assertEqual([(l["codigo"], l["vencido"]) for l in r["lotes"]], [("VENCIDO", True), ("PRONTO", False)])
        self.assertEqual(r["productos_con_lotes"], 2)
        # Conteo: faltan 15 kg → salen del lote que vence antes; sobran → quedan sin lote
        r = self.admin.post("/conteo", json={"lineas": [{"producto_id": self.hipo, "esperado": 30, "contado": 15}]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual({l["codigo"]: l["stock"] for l in self.lotes(self.hipo)["con_stock"]}, {"PRONTO": 5, "LEJOS": 10})
        r = self.admin.post("/conteo", json={"lineas": [{"producto_id": self.hipo, "esperado": 15, "contado": 18}]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.lotes(self.hipo)["con_stock"][0], {"id": 0, "codigo": "Sin lote", "vencimiento": None,
                                                                 "dias": None, "stock": 3})

    def test_productos_sin_lotes_no_cambian(self):
        sal = self.crear_producto(codigo="INS-050", nombre="Sal industrial")
        self.mover(sal, 10)
        self.mover(sal, -4, "venta")
        self.assertEqual(self.stock(sal), 6)
        self.assertIsNone(self.movimientos()[0]["lote"])
