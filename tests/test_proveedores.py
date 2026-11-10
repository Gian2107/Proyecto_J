"""Proveedores y compras por proveedor."""
from base import PruebaBase


class TestProveedores(PruebaBase):
    def setUp(self):
        super().setUp()
        self.molino = self.nuevo_proveedor("Molinos del Sur SAC", ruc="20123456789")
        self.azucarera = self.nuevo_proveedor("Azucarera Norte")
        r = self.admin.post("/productos", json={"codigo": "A", "nombre": "Harina", "unidad": "kg",
                                                "costo": 2.5, "proveedor_id": self.molino})
        self.harina = r.json()["id"]

    def nuevo_proveedor(self, nombre, **extra):
        r = self.admin.post("/proveedores", json={"nombre": nombre, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def compra(self, cantidad, cliente=None, estado=200, **extra):
        r = (cliente or self.admin).post(f"/productos/{self.harina}/movimientos",
                                         json={"cantidad": cantidad, "motivo": "compra", **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_validaciones(self):
        casos = {
            "sin nombre": ({"nombre": " "}, 400),
            "repetido (sin importar mayúsculas)": ({"nombre": "molinos del sur sac"}, 400),
            "RUC con letras": ({"nombre": "X", "ruc": "20ABC456789"}, 400),
            "RUC corto": ({"nombre": "X", "ruc": "2012"}, 400),
            "nombre largo": ({"nombre": "X" * 150}, 422),
        }
        for nombre, (datos, estado) in casos.items():
            with self.subTest(nombre):
                self.assertEqual(self.admin.post("/proveedores", json=datos).status_code, estado)
        self.assertEqual(self.op.post("/proveedores", json={"nombre": "Otro"}).status_code, 403)

    def test_compra_usa_el_proveedor_habitual(self):
        self.compra(10)
        self.assertEqual(self.movimientos()[0]["proveedor"], "Molinos del Sur SAC")

    def test_compra_con_otro_proveedor_o_sin_proveedor(self):
        self.compra(5, proveedor_id=self.azucarera, cliente=self.op)   # el operario también elige proveedor
        self.compra(5, proveedor_id=None)
        proveedores = [m["proveedor"] for m in self.movimientos()]
        self.assertEqual(proveedores, [None, "Azucarera Norte"])

    def test_solo_las_compras_llevan_proveedor(self):
        self.mover(self.harina, 5, "ajuste")
        self.assertIsNone(self.movimientos()[0]["proveedor"])

    def test_proveedor_desactivado_no_se_puede_elegir(self):
        self.admin.post(f"/proveedores/{self.azucarera}/activo", json={"activo": False})
        r = self.compra(1, proveedor_id=self.azucarera, estado=400)
        self.assertIn("desactivado", r["detail"])
        self.compra(1, proveedor_id=999, estado=400)

    def test_totales_por_proveedor(self):
        self.compra(10, costo_unitario=3)                     # S/ 30 a Molinos
        self.compra(4)                                        # S/ 12 a Molinos (costo actual 3)
        self.compra(2, proveedor_id=self.azucarera)           # S/ 6 a Azucarera
        lista = {p["nombre"]: p for p in self.admin.get("/proveedores").json()}
        self.assertEqual((lista["Molinos del Sur SAC"]["compras"], lista["Molinos del Sur SAC"]["total"]), (2, 42))
        self.assertEqual(lista["Molinos del Sur SAC"]["productos"], 1)
        self.assertEqual(lista["Azucarera Norte"]["total"], 6)
        detalle = self.admin.get(f"/proveedores/{self.molino}/compras").json()
        self.assertEqual((len(detalle["compras"]), detalle["total"]), (2, 42))
        self.assertEqual(detalle["productos"], [{"codigo": "A", "nombre": "Harina"}])

    def test_compra_anulada_no_suma(self):
        self.compra(10)
        mov = self.movimientos()[0]["id"]
        self.admin.post(f"/movimientos/{mov}/anular", json={"motivo": "Se registró dos veces"})
        molino = next(p for p in self.admin.get("/proveedores").json() if p["id"] == self.molino)
        self.assertEqual((molino["compras"], molino["total"]), (0, 0))

    def test_operario_ve_nombres_pero_no_montos(self):
        lista = self.op.get("/proveedores").json()
        self.assertEqual({p["nombre"] for p in lista}, {"Molinos del Sur SAC", "Azucarera Norte"})
        self.assertNotIn("total", lista[0])
        self.assertEqual(self.op.get(f"/proveedores/{self.molino}/compras").status_code, 403)

    def test_editar_producto_cambia_o_quita_el_habitual(self):
        base = {"codigo": "A", "nombre": "Harina", "tipo": "insumo", "unidad": "kg"}
        self.admin.put(f"/productos/{self.harina}", json=base)                       # sin enviar: se conserva
        self.assertEqual(self.producto(self.harina)["proveedor_id"], self.molino)
        self.admin.put(f"/productos/{self.harina}", json={**base, "proveedor_id": None})
        self.assertIsNone(self.producto(self.harina)["proveedor_id"])

    def test_editar_proveedor(self):
        r = self.admin.put(f"/proveedores/{self.azucarera}", json={"nombre": "Azucarera Norte EIRL",
                                                                    "telefono": "987 654 321"})
        self.assertEqual((r.json()["nombre"], r.json()["telefono"]), ("Azucarera Norte EIRL", "987 654 321"))
        r = self.admin.put(f"/proveedores/{self.azucarera}", json={"nombre": "Molinos del Sur SAC"})
        self.assertEqual(r.status_code, 400)
