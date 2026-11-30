"""Devoluciones con fallas, reproceso y reporte de insumos fiscalizados.

El caso es el de la fábrica: un lote rinde 157 cajas de 6 potes, se devuelven cajas y algunas
vuelven con fallas; esas se agregan a un lote nuevo (reproceso) y hay que saber cuánta materia
prima fiscalizada traían, para no contarla dos veces como salida."""
from base import PruebaBase, SessionLocal
from models import Almacen, ReprocesoInsumo

SODA_POR_LOTE = 50.0      # kg de soda cáustica por lote
CARBONATO_POR_LOTE = 120.0
CAJAS_POR_LOTE = 157
POTES = 6                 # potes por caja


class PruebaReproceso(PruebaBase):
    def setUp(self):
        super().setUp()
        nuevo = lambda **d: self.admin.post("/productos", json=d).json()["id"]
        self.soda = nuevo(codigo="SODA", nombre="Soda cáustica", unidad="kg", costo=4, fiscalizado=True)
        self.carb = nuevo(codigo="CARB", nombre="Carbonato de calcio", unidad="kg", costo=1, fiscalizado=True)
        self.agua = nuevo(codigo="AGUA", nombre="Agua", unidad="L", costo=0.01)
        self.pt = nuevo(codigo="DET", nombre="Detergente", unidad="pote", tipo="terminado", usa_lotes=True)
        self.caja = self.admin.put(f"/productos/{self.pt}/presentaciones",
                                   json={"presentaciones": [{"nombre": "Caja", "factor": POTES}]}).json()[0]["id"]
        r = self.admin.put(f"/productos/{self.pt}/receta", json={"rinde": CAJAS_POR_LOTE * POTES, "insumos": [
            {"insumo_id": self.soda, "cantidad": SODA_POR_LOTE},
            {"insumo_id": self.carb, "cantidad": CARBONATO_POR_LOTE},
            {"insumo_id": self.agua, "cantidad": 800}]})
        self.assertEqual(r.status_code, 200, r.text)
        for p, c in ((self.soda, 500), (self.carb, 1000), (self.agua, 10000)):
            self.mover(p, c)

    def registrar(self, cantidad, motivo, cliente=None, estado=200, **extra):
        r = (cliente or self.op).post(f"/productos/{self.pt}/movimientos",
                                      json={"cantidad": cantidad, "motivo": motivo, "presentacion_id": self.caja, **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def producir_lote(self, codigo="L1", cajas=CAJAS_POR_LOTE, **extra):
        return self.registrar(cajas, "producción terminada", lote=codigo, **extra)

    def lote_id(self, codigo):
        return next(l["id"] for l in self.admin.get(f"/productos/{self.pt}/lotes").json()["con_stock"]
                    if l["codigo"] == codigo)

    def en_almacen(self, nombre):
        prod = self.producto(self.pt)
        alm = next(a for a in self.admin.get("/almacenes").json() if a["nombre"] == nombre)
        return prod["stock_almacenes"].get(str(alm["id"]), 0)

    def caso_del_ejemplo(self):
        """Lote L1 de 157 cajas; salen 100, vuelven 30 y 5 de ellas con fallas."""
        self.producir_lote("L1")
        l1 = self.lote_id("L1")
        self.registrar(-100, "venta", lote_id=l1)
        r = self.registrar(30, "devolución", lote="L1", defectuosas=5)
        return l1, r


class TestDevolucion(PruebaReproceso):
    def test_las_con_fallas_van_al_almacen_reproceso(self):
        _l1, r = self.caso_del_ejemplo()
        self.assertEqual(r["con_fallas"], {"cantidad": 5 * POTES, "almacen": "Reproceso"})
        self.assertEqual(self.en_almacen("Reproceso"), 5 * POTES)
        self.assertEqual(self.en_almacen("Almacén principal"), (57 + 25) * POTES)
        almacen = next(a for a in self.admin.get("/almacenes").json() if a["nombre"] == "Reproceso")
        self.assertTrue(almacen["reproceso"])
        self.assertFalse(almacen["principal"])

    def test_no_se_vende_desde_reproceso(self):
        l1, _ = self.caso_del_ejemplo()
        rep = next(a["id"] for a in self.admin.get("/almacenes").json() if a["reproceso"])
        r = self.registrar(-1, "venta", lote_id=l1, almacen_id=rep, estado=400)
        self.assertIn("devuelto con fallas", r["detail"])

    def test_merma_desde_reproceso(self):
        """Las cajas con fallas que ya no sirven se dan de baja como merma."""
        l1, _ = self.caso_del_ejemplo()
        rep = next(a["id"] for a in self.admin.get("/almacenes").json() if a["reproceso"])
        self.registrar(-2, "merma: roto", lote_id=l1, almacen_id=rep)
        self.assertEqual(self.en_almacen("Reproceso"), 3 * POTES)

    def test_el_lote_tiene_que_existir(self):
        self.producir_lote("L1")
        r = self.registrar(2, "devolución", lote="L9", estado=400)
        self.assertIn("no existe", r["detail"])

    def test_fallas_no_mas_que_lo_devuelto(self):
        self.producir_lote("L1")
        self.registrar(2, "devolución", lote="L1", defectuosas=3, estado=400)

    def test_anular_la_devolucion_deshace_las_dos_partes(self):
        self.caso_del_ejemplo()
        devolucion = next(m for m in self.movimientos() if m["motivo"] == "devolución")
        antes = self.stock(self.pt)
        r = self.admin.post(f"/movimientos/{devolucion['id']}/anular", json={"motivo": "me equivoqué"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.stock(self.pt), antes - 30 * POTES)
        self.assertEqual(self.en_almacen("Reproceso"), 0)

    def test_todo_con_fallas(self):
        self.producir_lote("L1")
        self.registrar(-10, "venta", lote_id=self.lote_id("L1"))
        r = self.registrar(4, "devolución", lote="L1", defectuosas=4)
        self.assertEqual(r["almacen"], "Reproceso")
        self.assertEqual(self.en_almacen("Reproceso"), 4 * POTES)

    def test_sin_fallas_no_crea_el_almacen(self):
        self.producir_lote("L1")
        self.registrar(-10, "venta", lote_id=self.lote_id("L1"))
        self.registrar(3, "devolución", lote="L1")
        self.assertEqual([a["nombre"] for a in self.admin.get("/almacenes").json()], ["Almacén principal"])


class TestProduccionConReproceso(PruebaReproceso):
    def test_materia_prima_que_traen_las_cinco_cajas(self):
        l1, _ = self.caso_del_ejemplo()
        soda_antes = self.stock(self.soda)
        # Lote nuevo: 1 tanda (157 cajas de materia prima nueva) + 5 cajas con fallas; salieron 161 (1 de merma)
        r = self.registrar(161, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1,
                           base_receta=CAJAS_POR_LOTE)
        contenido = {c["nombre"]: c["cantidad"] for c in r["reproceso"]["contenido"]}
        self.assertAlmostEqual(contenido["Soda cáustica"], SODA_POR_LOTE * 5 / CAJAS_POR_LOTE, places=4)
        self.assertAlmostEqual(contenido["Carbonato de calcio"], CARBONATO_POR_LOTE * 5 / CAJAS_POR_LOTE, places=4)
        # La materia prima nueva es la de una tanda completa, no la de 161 cajas
        self.assertAlmostEqual(soda_antes - self.stock(self.soda), SODA_POR_LOTE, places=4)
        self.assertEqual(self.en_almacen("Reproceso"), 0)
        self.assertEqual(self.lote_id("L2") > 0, True)

    def test_usa_lo_que_de_verdad_consumio_el_lote(self):
        # Si el lote original llevó otra cantidad (se cambió la receta después), vale la del lote
        l1, _ = self.caso_del_ejemplo()
        self.admin.put(f"/productos/{self.pt}/receta", json={"rinde": CAJAS_POR_LOTE * POTES, "insumos": [
            {"insumo_id": self.soda, "cantidad": 99}]})
        r = self.registrar(5, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1, base_receta=0)
        contenido = {c["nombre"]: c["cantidad"] for c in r["reproceso"]["contenido"]}
        self.assertAlmostEqual(contenido["Soda cáustica"], SODA_POR_LOTE * 5 / CAJAS_POR_LOTE, places=4)
        self.assertEqual(r["consumos"], [])

    def test_vista_previa(self):
        l1, _ = self.caso_del_ejemplo()
        r = self.op.get(f"/productos/{self.pt}/reproceso", params={"cantidad": 5 * POTES, "lote_id": l1}).json()
        self.assertEqual(r["stock"], 5 * POTES)
        self.assertFalse(r["estimado"])
        soda = next(c for c in r["contenido"] if c["nombre"] == "Soda cáustica")
        self.assertTrue(soda["fiscalizado"])
        self.assertAlmostEqual(soda["cantidad"], SODA_POR_LOTE * 5 / CAJAS_POR_LOTE, places=4)

    def test_no_reprocesa_lo_que_no_hay(self):
        l1, _ = self.caso_del_ejemplo()
        r = self.registrar(160, "producción terminada", lote="L2", reproceso=6, reproceso_lote_id=l1, estado=400)
        self.assertIn("Reproceso", r["detail"])

    def test_reproceso_de_un_reproceso(self):
        # L2 trae materia prima nueva y la de L1; las fallas de L2 traen la mezcla de las dos
        l1, _ = self.caso_del_ejemplo()
        self.registrar(162, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1)
        l2 = self.lote_id("L2")
        self.registrar(-10, "venta", lote_id=l2)
        self.registrar(2, "devolución", lote="L2", defectuosas=2)
        r = self.registrar(2, "producción terminada", lote="L3", reproceso=2, reproceso_lote_id=l2, base_receta=0)
        soda = next(c["cantidad"] for c in r["reproceso"]["contenido"] if c["nombre"] == "Soda cáustica")
        # L2: 157 cajas de soda nueva + 5 cajas de L1, en 162 cajas: cada caja trae lo mismo que una de L1
        self.assertAlmostEqual(soda, SODA_POR_LOTE * 2 / CAJAS_POR_LOTE, places=4)

    def test_anular_devuelve_las_cajas_a_reproceso(self):
        l1, _ = self.caso_del_ejemplo()
        self.registrar(162, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1)
        produccion = next(m for m in self.movimientos() if m["motivo"] == "producción terminada" and m["cantidad"] == 162 * POTES)
        antes = self.stock(self.pt)
        r = self.admin.post(f"/movimientos/{produccion['id']}/anular", json={"motivo": "prueba"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["stock_actual"], antes - 162 * POTES + 5 * POTES)
        self.assertEqual(self.stock(self.pt), antes - 157 * POTES)
        self.assertEqual(self.en_almacen("Reproceso"), 5 * POTES)

    def test_trazabilidad_del_lote_nuevo(self):
        l1, _ = self.caso_del_ejemplo()
        self.registrar(162, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1)
        t = self.admin.get(f"/lotes/{self.lote_id('L2')}").json()
        prod = next(m for m in t["movimientos"] if m["motivo"] == "producción terminada")
        nombres = {i["producto"] for i in prod["materia_reprocesada"]}
        self.assertIn("Soda cáustica", nombres)
        self.assertIn("Detergente", {i["producto"] for i in prod["insumos"]})
        # En L1 se ve que sus cajas con fallas se usaron en L2
        t1 = self.admin.get(f"/lotes/{l1}").json()
        usado = next(m for m in t1["movimientos"] if m["motivo"].startswith("reprocesado"))
        self.assertEqual(usado["produccion"]["lote"], "L2")
        devuelto = next(m for m in t1["movimientos"] if m["motivo"].startswith("devolución con fallas"))
        self.assertNotIn("produccion", devuelto)


class TestReporteFiscalizados(PruebaReproceso):
    def test_no_cuenta_dos_veces_lo_reprocesado(self):
        l1, _ = self.caso_del_ejemplo()
        self.registrar(162, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1)
        r = self.op.get("/reportes/fiscalizados").json()
        self.assertEqual([i["nombre"] for i in r["insumos"]], ["Carbonato de calcio", "Soda cáustica"])
        soda = next(i for i in r["insumos"] if i["nombre"] == "Soda cáustica")
        self.assertEqual(soda["stock_inicial"], 0)
        self.assertEqual(soda["compras"], 500)
        self.assertAlmostEqual(soda["consumo"], 2 * SODA_POR_LOTE, places=4)
        self.assertAlmostEqual(soda["reprocesado"], SODA_POR_LOTE * 5 / CAJAS_POR_LOTE, places=4)
        self.assertAlmostEqual(soda["stock_final"], 500 - 2 * SODA_POR_LOTE, places=4)
        self.assertEqual(len(r["producciones"]), 2)
        l2 = next(p for p in r["producciones"] if p["lote"] == "L2")
        self.assertEqual(l2["reprocesado"], 5 * POTES)
        self.assertAlmostEqual(l2["insumos"][str(self.soda)]["nuevo"], SODA_POR_LOTE, places=4)

    def test_produccion_anulada_no_cuenta(self):
        l1, _ = self.caso_del_ejemplo()
        self.registrar(162, "producción terminada", lote="L2", reproceso=5, reproceso_lote_id=l1)
        produccion = next(m for m in self.movimientos() if m["cantidad"] == 162 * POTES)
        self.admin.post(f"/movimientos/{produccion['id']}/anular", json={"motivo": "prueba"})
        soda = next(i for i in self.op.get("/reportes/fiscalizados").json()["insumos"] if i["nombre"] == "Soda cáustica")
        self.assertEqual(soda["reprocesado"], 0)
        self.assertAlmostEqual(soda["consumo"], SODA_POR_LOTE, places=4)
        with SessionLocal() as db:
            self.assertEqual(db.query(ReprocesoInsumo).count(), 3)   # se guarda, pero no cuenta

    def test_periodo_sin_movimientos(self):
        self.caso_del_ejemplo()
        r = self.op.get("/reportes/fiscalizados", params={"desde": "2020-01-01", "hasta": "2020-01-31"}).json()
        soda = next(i for i in r["insumos"] if i["nombre"] == "Soda cáustica")
        self.assertEqual((soda["stock_inicial"], soda["consumo"], soda["stock_final"]), (0, 0, 0))

    def test_marca_de_fiscalizado(self):
        self.assertTrue(self.producto(self.soda)["fiscalizado"])
        self.assertFalse(self.producto(self.agua)["fiscalizado"])

    def test_un_producto_terminado_no_es_fiscalizado(self):
        r = self.admin.post("/productos", json={"codigo": "PT-X", "nombre": "Detergente", "tipo": "terminado",
                                                "unidad": "unidad", "fiscalizado": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(self.producto(r.json()["id"])["fiscalizado"])
