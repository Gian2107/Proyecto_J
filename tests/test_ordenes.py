"""Órdenes de compra: se emiten (numeradas), se imprimen, se reciben o se anulan. No mueven stock."""
from base import PruebaBase


class TestOrdenes(PruebaBase):
    def setUp(self):
        super().setUp()
        r = self.admin.post("/proveedores", json={"nombre": "Químicos del Norte", "ruc": "20123456789"})
        self.assertEqual(r.status_code, 200, r.text)
        self.prov = r.json()["id"]
        self.soda = self.crear_producto(codigo="SODA-01", nombre="Soda cáustica", minimo=50)
        self.pote = self.crear_producto(codigo="POTE-1", nombre="Pote 500 g", unidad="unidad", minimo=100)

    def emitir(self, estado=200, quien=None, **cambios):
        datos = {"proveedor_id": self.prov, "nota": "Entregar en planta",
                 "lineas": [{"producto_id": self.soda, "cantidad": 50, "costo_unitario": 4.5},
                            {"producto_id": self.pote, "cantidad": 100, "costo_unitario": 0.35}], **cambios}
        r = (quien or self.admin).post("/ordenes", json=datos)
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_emitir_numerada_sin_mover_stock(self):
        o = self.emitir()
        self.assertEqual(o["numero"], "OC-0001")
        self.assertEqual(o["estado"], "pendiente")
        self.assertEqual(o["total"], 260.0)                  # 50 × 4.50 + 100 × 0.35
        self.assertEqual(o["proveedor"]["ruc"], "20123456789")
        self.assertEqual(self.emitir()["numero"], "OC-0002")
        self.assertEqual(self.stock(self.soda), 0)           # la orden no mueve stock
        self.assertEqual([x["numero"] for x in self.admin.get("/ordenes").json()], ["OC-0002", "OC-0001"])
        self.assertIn("Emitió la orden de compra OC-0002 a Químicos del Norte",
                      self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_solo_el_administrador(self):
        self.emitir(403, quien=self.op)
        self.assertEqual(self.op.get("/ordenes").status_code, 403)
        self.assertEqual(self.op.get("/ordenes", headers={"accept": "text/html"}, follow_redirects=False)
                         .headers["location"], "/")

    def test_reglas_de_las_lineas(self):
        terminado = self.crear_producto(codigo="PT-1", nombre="Lavavajilla", tipo="terminado")
        r = self.emitir(400, lineas=[{"producto_id": terminado, "cantidad": 5}])
        self.assertIn("no se compra", r["detail"])
        self.emitir(400, lineas=[{"producto_id": self.soda, "cantidad": 5}, {"producto_id": self.soda, "cantidad": 2}])
        self.emitir(422, lineas=[{"producto_id": self.soda, "cantidad": 0}])
        self.emitir(422, lineas=[])
        self.emitir(400, proveedor_id=9999)
        self.assertEqual(self.emitir(proveedor_id=None)["proveedor"], None)   # sin proveedor también vale

    def test_recibir_y_anular(self):
        o = self.emitir()
        r = self.admin.post(f"/ordenes/{o['id']}/recibida", json={"detalle": "F001-889"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["estado"], r.json()["detalle_cierre"]), ("recibida", "F001-889"))
        self.assertEqual(self.admin.post(f"/ordenes/{o['id']}/anular", json={"detalle": "ya no"}).status_code, 400)

        o2 = self.emitir()
        self.assertEqual(self.admin.post(f"/ordenes/{o2['id']}/anular", json={"detalle": " "}).status_code, 400)
        r = self.admin.post(f"/ordenes/{o2['id']}/anular", json={"detalle": "El proveedor no tiene stock"})
        self.assertEqual(r.json()["estado"], "anulada")
        self.assertEqual([x["numero"] for x in self.admin.get("/ordenes", params={"estado": "pendiente"}).json()], [])
        self.assertEqual(self.admin.get("/ordenes/9999").status_code, 404)
