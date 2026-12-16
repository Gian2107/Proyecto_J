"""Mezclas separadas y cantidades reales en la producción.

El caso de la planta: una tanda de lavavajilla se seca antes de echar todo. Se separan 60 kg de mezcla
(con la soda y parte del carbonato que alcanzaron a echar) y luego se agregan por porciones a otros
lotes. La soda se descuenta una sola vez, el día de la mezcla; cada lote que recibe una porción sabe
cuánta soda trae y pide menos soda nueva."""
from base import PruebaBase
from models import ReprocesoInsumo

SODA, CARB, AGUA = 50.0, 120.0, 800.0      # receta por tanda de 600 potes


class TestMezclas(PruebaBase):
    def setUp(self):
        super().setUp()
        nuevo = lambda **d: self.admin.post("/productos", json=d).json()["id"]
        self.soda = nuevo(codigo="SODA", nombre="Soda cáustica", unidad="kg", costo=4, fiscalizado=True)
        self.carb = nuevo(codigo="CARB", nombre="Carbonato de calcio", unidad="kg", costo=1, fiscalizado=True)
        self.agua = nuevo(codigo="AGUA", nombre="Agua", unidad="L", costo=0.01)
        self.pt = nuevo(codigo="LAVA", nombre="Lavavajilla", unidad="pote", tipo="terminado", usa_lotes=True)
        r = self.admin.put(f"/productos/{self.pt}/receta", json={"rinde": 600, "insumos": [
            {"insumo_id": self.soda, "cantidad": SODA}, {"insumo_id": self.carb, "cantidad": CARB},
            {"insumo_id": self.agua, "cantidad": AGUA}]})
        self.assertEqual(r.status_code, 200, r.text)
        for p, c in ((self.soda, 500), (self.carb, 1000), (self.agua, 10000)):
            self.mover(p, c)

    def separar(self, estado=200, quien=None, **cambios):
        datos = {"peso": 60, "insumos": [{"insumo_id": self.soda, "cantidad": 50},
                                         {"insumo_id": self.carb, "cantidad": 40}], "nota": "Se secó", **cambios}
        r = (quien or self.op).post(f"/productos/{self.pt}/mezclas", json=datos)
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def producir(self, cantidad=600, lote="L2", estado=200, **extra):
        r = self.op.post(f"/productos/{self.pt}/movimientos",
                         json={"cantidad": cantidad, "motivo": "producción terminada", "lote": lote, **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_separar_descuenta_lo_que_se_echo_una_sola_vez(self):
        m = self.separar()
        self.assertEqual(m["codigo"], "MZ-0001")
        self.assertEqual((m["peso"], m["restante"]), (60, 60))
        self.assertEqual(self.stock(self.soda), 450)          # 500 − 50
        self.assertEqual(self.stock(self.carb), 960)          # 1000 − 40
        self.assertEqual(self.stock(self.agua), 10000)        # el agua no se alcanzó a echar
        self.assertEqual(self.stock(self.pt), 0)              # la mezcla no es producto terminado
        self.assertEqual({c["nombre"]: c["por_kg"] for c in m["contenido"]},
                         {"Soda cáustica": round(50 / 60, 6), "Carbonato de calcio": round(40 / 60, 6)})
        self.assertEqual(self.separar()["codigo"], "MZ-0002")

    def test_agregar_una_porcion_pide_menos_insumo_nuevo(self):
        m = self.separar()
        r = self.producir(mezcla_id=m["id"], mezcla_peso=30)   # la mitad: trae 25 kg de soda y 20 de carbonato
        self.assertEqual(r["mezcla"], {"codigo": "MZ-0001", "peso": 30, "queda": 30})
        descontado = {c["nombre"]: c["cantidad"] for c in r["consumos"]}
        self.assertEqual(descontado, {"Soda cáustica": 25, "Carbonato de calcio": 100, "Agua": 800})
        self.assertEqual(self.stock(self.soda), 425)          # 450 − 25 nuevos
        traen = {x.insumo_id: x.cantidad for x in self.db.query(ReprocesoInsumo).all()}
        self.assertEqual(traen, {self.soda: 25, self.carb: 20})
        restante = self.op.get(f"/productos/{self.pt}/mezclas").json()[0]["restante"]
        self.assertEqual(restante, 30)
        self.producir(mezcla_id=m["id"], mezcla_peso=31, lote="L3", estado=400)   # solo quedan 30
        self.producir(mezcla_id=m["id"], mezcla_peso=30, lote="L3")
        self.assertEqual(self.op.get(f"/productos/{self.pt}/mezclas").json(), [])  # ya no queda nada

    def test_fiscalizados_cuentan_la_soda_una_vez(self):
        m = self.separar()
        self.producir(mezcla_id=m["id"], mezcla_peso=60)
        rep = self.admin.get("/reportes/fiscalizados").json()
        soda = next(i for i in rep["insumos"] if i["nombre"] == "Soda cáustica")
        self.assertEqual(soda["consumo"], 50)                 # 50 en la mezcla + 0 nuevos en el lote
        self.assertEqual(soda["reprocesado"], 50)             # y en el lote se ve que venía en la mezcla
        filas = {p["mezcla"] or p["lote"]: p for p in rep["producciones"]}
        self.assertEqual(filas["MZ-0001 (60 kg)"]["insumos"][str(self.soda)]["nuevo"], 50)
        self.assertEqual(filas["L2"]["insumos"][str(self.soda)], {"nuevo": 0, "reprocesado": 50})

    def test_cantidades_reales_reemplazan_la_receta(self):
        reales = [{"insumo_id": self.soda, "cantidad": 55}, {"insumo_id": self.carb, "cantidad": 110},
                  {"insumo_id": self.agua, "cantidad": 0}]
        r = self.producir(consumos_reales=reales)
        self.assertEqual({c["nombre"]: c["cantidad"] for c in r["consumos"]},
                         {"Soda cáustica": 55, "Carbonato de calcio": 110})
        self.assertEqual(self.stock(self.soda), 445)
        self.assertEqual(self.stock(self.agua), 10000)
        self.producir(consumos_reales=[{"insumo_id": self.soda, "cantidad": 999}], lote="L3", estado=400)  # no alcanza
        self.producir(consumos_reales=[{"insumo_id": self.pt, "cantidad": 1}], lote="L3", estado=400)      # sí mismo

    def test_baja_y_anulacion(self):
        m = self.separar()
        self.assertEqual(self.op.post(f"/mezclas/{m['id']}/baja", json={"peso": 10, "motivo": " "}).status_code, 400)
        r = self.op.post(f"/mezclas/{m['id']}/baja", json={"peso": 10, "motivo": "Se endureció"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["restante"], 50)
        self.assertEqual(self.stock(self.soda), 450)          # la baja no devuelve insumos
        self.assertIn("MZ-0001", self.admin.get("/registro").json()["registro"][0]["descripcion"])

        origen = next(x for x in self.movimientos() if x["motivo"].startswith("mezcla separada"))
        r = self.admin.post(f"/movimientos/{origen['id']}/anular", json={"motivo": "Error"})
        self.assertEqual(r.status_code, 400)                  # ya se usó en parte
        self.assertIn("ya se usó", r.json()["detail"])

        m2 = self.separar(peso=20, insumos=[{"insumo_id": self.soda, "cantidad": 5}])
        origen2 = next(x for x in self.movimientos() if x["motivo"].startswith("mezcla separada MZ-0002"))
        r = self.admin.post(f"/movimientos/{origen2['id']}/anular", json={"motivo": "Se anotó dos veces"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.stock(self.soda), 450)          # la soda vuelve
        self.assertEqual([x["codigo"] for x in self.op.get(f"/productos/{self.pt}/mezclas").json()], ["MZ-0001"])
        self.producir(mezcla_id=m2["id"], mezcla_peso=1, estado=400)

    def test_reglas(self):
        self.separar(400, insumos=[{"insumo_id": self.soda, "cantidad": 0}])          # nada echado
        self.separar(400, insumos=[{"insumo_id": self.soda, "cantidad": 999}])        # no alcanza
        self.separar(422, peso=0)
        otro = self.admin.post("/productos", json={"codigo": "OTRO", "nombre": "Otro", "tipo": "terminado"}).json()["id"]
        m = self.separar()
        r = self.op.post(f"/productos/{otro}/movimientos", json={"cantidad": 10, "motivo": "producción terminada",
                                                                  "mezcla_id": m["id"], "mezcla_peso": 5})
        self.assertEqual(r.status_code, 400)                  # la mezcla es de otro producto
        r = self.op.post(f"/productos/{self.pt}/movimientos", json={"cantidad": -1, "motivo": "venta",
                                                                     "mezcla_id": m["id"], "mezcla_peso": 5})
        self.assertEqual(r.status_code, 400)

    def test_seccion_del_inventario_y_detalle(self):
        m = self.separar()
        self.producir(mezcla_id=m["id"], mezcla_peso=30)
        lista = self.op.get("/mezclas").json()
        self.assertEqual([(x["codigo"], x["producto"], x["restante"]) for x in lista], [("MZ-0001", "Lavavajilla", 30)])
        d = self.op.get(f"/mezclas/{m['id']}").json()
        self.assertEqual(len(d["en_lotes"]), 1)
        self.assertEqual((d["en_lotes"][0]["lote"], d["en_lotes"][0]["peso"]), ("L2", 30))
        self.assertEqual({i["nombre"]: i["cantidad"] for i in d["en_lotes"][0]["insumos"]},
                         {"Soda cáustica": 25, "Carbonato de calcio": 20})
        self.producir(mezcla_id=m["id"], mezcla_peso=30, lote="L3")
        self.assertEqual(self.op.get("/mezclas").json(), [])                     # ya no queda: sale de la sección
        self.assertEqual([x["codigo"] for x in self.op.get("/mezclas", params={"todas": True}).json()], ["MZ-0001"])
        self.assertEqual(self.op.get("/mezclas/999").status_code, 404)

