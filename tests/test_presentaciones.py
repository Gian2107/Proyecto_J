"""Presentaciones: registrar en cilindros, bidones o cajas y guardar en la unidad del producto."""
from base import PruebaBase


class TestPresentaciones(PruebaBase):
    def setUp(self):
        super().setUp()
        self.hipo = self.crear_producto(codigo="INS-001", nombre="Hipoclorito", unidad="kg", minimo=100)

    def guardar(self, presentaciones, producto=None, estado=200, cliente=None):
        r = (cliente or self.admin).put(f"/productos/{producto or self.hipo}/presentaciones",
                                        json={"presentaciones": presentaciones})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_crear_editar_y_quitar(self):
        lista = self.guardar([{"nombre": "Cilindro", "factor": 200}, {"nombre": "Bidón", "factor": 20}])
        self.assertEqual([(p["nombre"], p["factor"]) for p in lista], [("Bidón", 20), ("Cilindro", 200)])
        self.assertEqual(self.producto(self.hipo)["presentaciones"], lista)
        bidon, cilindro = lista
        # Editar el cilindro, quitar el bidón y agregar un balde
        lista = self.guardar([{"id": cilindro["id"], "nombre": "Cilindro grande", "factor": 250},
                              {"nombre": "Balde", "factor": 18.5}])
        self.assertEqual([(p["nombre"], p["factor"]) for p in lista], [("Balde", 18.5), ("Cilindro grande", 250)])
        self.assertEqual(lista[1]["id"], cilindro["id"])

    def test_validaciones(self):
        self.guardar([{"nombre": "", "factor": 10}], estado=400)
        self.guardar([{"nombre": "Caja", "factor": 0}], estado=400)
        self.guardar([{"nombre": "Caja", "factor": -3}], estado=400)
        self.guardar([{"nombre": "Caja", "factor": 12}, {"nombre": "caja", "factor": 6}], estado=400)
        self.assertIn("ya es la unidad", self.guardar([{"nombre": "KG", "factor": 1}], estado=400)["detail"])
        self.guardar([{"nombre": f"P{i}", "factor": i + 1} for i in range(11)], estado=422)
        self.guardar([{"nombre": "Caja", "factor": 12}], cliente=self.op, estado=403)
        otro = self.crear_producto(codigo="X", nombre="Otro")
        ajena = self.guardar([{"nombre": "Saco", "factor": 50}], producto=otro)[0]
        self.guardar([{"id": ajena["id"], "nombre": "Saco", "factor": 50}], estado=400)   # es de otro producto

    def test_movimientos_en_presentacion(self):
        cilindro, = self.guardar([{"nombre": "Cilindro", "factor": 200}])
        # Compra de 3 cilindros a S/ 240 cada uno: entran 600 kg a S/ 1.20 el kg
        r = self.admin.post(f"/productos/{self.hipo}/movimientos", json={
            "cantidad": 3, "motivo": "compra", "costo_unitario": 240, "presentacion_id": cilindro["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["stock_actual"], 600)
        p = self.producto(self.hipo)
        self.assertEqual((p["stock"], p["costo"], p["valor"]), (600, 1.2, 720))
        m = self.movimientos()[0]
        self.assertEqual((m["cantidad"], m["presentacion"], m["cantidad_presentacion"]), (600, "Cilindro (200 kg)", 3))
        # Salida de medio cilindro, registrada por el operario
        r = self.op.post(f"/productos/{self.hipo}/movimientos", json={
            "cantidad": -0.5, "motivo": "consumo en producción", "presentacion_id": cilindro["id"]})
        self.assertEqual(r.json()["stock_actual"], 500)
        self.assertEqual(self.movimientos()[0]["cantidad_presentacion"], 0.5)
        # No alcanza para 3 cilindros más
        r = self.op.post(f"/productos/{self.hipo}/movimientos", json={
            "cantidad": -3, "motivo": "venta", "presentacion_id": cilindro["id"]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("hay 500 kg", r.json()["detail"])
        # Quitar la presentación no cambia lo ya registrado
        self.guardar([])
        self.assertEqual(self.movimientos()[0]["presentacion"], "Cilindro (200 kg)")
        self.assertEqual(self.stock(self.hipo), 500)

    def test_presentacion_de_otro_producto(self):
        otro = self.crear_producto(codigo="X", nombre="Otro")
        caja, = self.guardar([{"nombre": "Caja", "factor": 12}], producto=otro)
        r = self.admin.post(f"/productos/{self.hipo}/movimientos", json={
            "cantidad": 1, "motivo": "compra", "presentacion_id": caja["id"]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.stock(self.hipo), 0)

    def test_produccion_en_cajas_descuenta_la_receta(self):
        lejia = self.crear_producto(codigo="PT-001", nombre="Lejía 1 L", unidad="unidad", tipo="terminado")
        caja, = self.guardar([{"nombre": "Caja", "factor": 12}], producto=lejia)
        self.mover(self.hipo, 100)
        r = self.admin.put(f"/productos/{lejia}/receta", json={"rinde": 1, "insumos": [
            {"insumo_id": self.hipo, "cantidad": 0.25}]})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.admin.post(f"/productos/{lejia}/movimientos", json={
            "cantidad": 2, "motivo": "producción terminada", "presentacion_id": caja["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.stock(lejia), 24)                 # 2 cajas × 12
        self.assertEqual(self.stock(self.hipo), 94)              # 24 × 0.25 kg
