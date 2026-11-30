"""Lo que encontró la prueba «como un cliente que la abre por primera vez» (noviembre 2026)."""
from base import PruebaBase

INICIAL = "inventario inicial"


class TestStockInicial(PruebaBase):
    def test_se_carga_una_vez_y_no_es_compra(self):
        soda = self.crear_producto("SODA", "Soda cáustica")
        r = self.admin.post(f"/productos/{soda}/movimientos",
                            json={"cantidad": 300, "motivo": INICIAL, "costo_unitario": 4.5})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.stock(soda), 300)
        self.assertEqual(self.producto(soda)["costo"], 4.5)          # pasa a ser el costo del producto
        resumen = self.admin.get("/reportes/resumen").json()
        self.assertEqual(resumen["dinero"]["compras"], 0)            # no infla las compras
        # Después de cualquier movimiento ya no se puede: se corrige con el conteo físico
        r = self.admin.post(f"/productos/{soda}/movimientos", json={"cantidad": 10, "motivo": INICIAL})
        self.assertEqual(r.status_code, 400)
        self.assertIn("conteo físico", r.json()["detail"])

    def test_en_fiscalizados_es_stock_inicial(self):
        r = self.admin.post("/productos", json={"codigo": "CARB", "nombre": "Carbonato", "unidad": "kg", "fiscalizado": True})
        carb = r.json()["id"]
        self.mover(carb, 1000, INICIAL)
        self.mover(carb, 200)                                         # una compra de verdad
        fila = next(i for i in self.admin.get("/reportes/fiscalizados").json()["insumos"] if i["id"] == carb)
        self.assertEqual((fila["stock_inicial"], fila["compras"], fila["otras_entradas"], fila["stock_final"]),
                         (1000, 200, 0, 1200))

    def test_el_primer_conteo_de_un_producto_nuevo_es_su_stock_inicial(self):
        nuevo, viejo = self.crear_producto("A", "Nuevo"), self.crear_producto("B", "Con historia")
        self.mover(viejo, 5)
        r = self.admin.post("/conteo", json={"lineas": [{"producto_id": nuevo, "esperado": 0, "contado": 40},
                                                        {"producto_id": viejo, "esperado": 5, "contado": 8}]})
        self.assertEqual(r.status_code, 200, r.text)
        motivos = {}
        for m in self.movimientos():                                   # del más reciente al más antiguo
            motivos.setdefault(m["producto"], m["motivo"])
        self.assertEqual(motivos["Nuevo"], INICIAL)
        self.assertTrue(motivos["Con historia"].startswith("ajuste por conteo físico"))


class TestProductoNuevo(PruebaBase):
    def test_recien_creado_no_es_alarma(self):
        p = self.crear_producto("X", "Recién creado", minimo=50)
        self.assertEqual(self.producto(p)["estado"], "nuevo")
        self.assertEqual(self.admin.get("/reportes/resumen").json()["reponer"], 0)
        self.assertEqual(self.admin.get("/reportes/stock-bajo").json()["productos"], [])
        self.assertEqual(self.admin.get(f"/productos/{p}/detalle").json()["estado"], "nuevo")
        # Cuando ya se movió y se acabó, sí es agotado
        self.mover(p, 3)
        self.mover(p, -3, "consumo en producción")
        self.assertEqual(self.producto(p)["estado"], "agotado")

    def test_la_receta_da_costo_al_producto_sin_costo(self):
        r = self.admin.post("/productos", json={"codigo": "I", "nombre": "Insumo", "unidad": "kg", "costo": 2})
        insumo = r.json()["id"]
        pt = self.crear_producto("PT", "Terminado", unidad="pote", tipo="terminado")
        self.admin.put(f"/productos/{pt}/receta", json={"rinde": 10, "insumos": [{"insumo_id": insumo, "cantidad": 5}]})
        self.assertEqual(self.producto(pt)["costo"], 1)               # 5 kg × S/ 2 / 10 potes


class TestResumenYPasos(PruebaBase):
    def test_una_produccion_cuenta_como_un_movimiento(self):
        insumo = self.crear_producto("I", "Insumo")
        pt = self.crear_producto("PT", "Terminado", tipo="terminado")
        self.admin.put(f"/productos/{pt}/receta", json={"rinde": 1, "insumos": [{"insumo_id": insumo, "cantidad": 1}]})
        self.mover(insumo, 10)
        self.mover(pt, 4, "producción terminada")                     # + 1 consumo automático del insumo
        hoy = self.admin.get("/reportes/resumen").json()["hoy"]
        self.assertEqual((hoy["entradas"], hoy["salidas"]), (2, 0))

    def test_primeros_pasos(self):
        e = self.admin.get("/primeros-pasos").json()
        self.assertEqual((e["productos"], e["stock"], e["equipo"], e["correo"]), (False, False, True, False))
        p = self.crear_producto()
        self.mover(p, 3, INICIAL)
        e = self.admin.get("/primeros-pasos").json()
        self.assertTrue(e["productos"] and e["stock"])
        self.assertEqual(self.op.get("/primeros-pasos").status_code, 403)
