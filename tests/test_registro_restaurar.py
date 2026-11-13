"""Registro de cambios y restaurar una copia de seguridad desde la app."""
from base import CLAVE, PruebaBase, TestClient, main


class TestRegistroDeCambios(PruebaBase):
    def registro(self, **filtros):
        r = self.admin.get("/registro", params=filtros)
        self.assertEqual(r.status_code, 200, r.text)
        return [f["descripcion"] for f in r.json()["registro"]]

    def test_anota_quien_cambio_que(self):
        a = self.crear_producto(codigo="INS-001", nombre="Hipoclorito", minimo=10)
        self.admin.put(f"/productos/{a}", json={"codigo": "INS-001", "nombre": "Hipoclorito 13%", "tipo": "insumo",
                                                 "unidad": "kg", "stock_minimo": 40})
        self.admin.put(f"/productos/{a}/presentaciones", json={"presentaciones": [{"nombre": "Cilindro", "factor": 200}]})
        m = self.mover(a, 50)
        self.admin.post(f"/movimientos/{m['id'] if 'id' in m else self.movimientos()[0]['id']}/anular",
                        json={"motivo": "cantidad equivocada"})
        self.admin.post("/usuarios", json={"username": "ana", "nombre": "Ana Ruiz", "clave": "clave1234", "rol": "operario"})
        self.admin.post("/proveedores", json={"nombre": "Químicos del Sur"})
        textos = self.registro()
        self.assertIn("Creó el proveedor Químicos del Sur", textos[0])
        self.assertIn("Creó el usuario Ana Ruiz (ana) como operario", textos[1])
        self.assertIn("Anuló +50 kg de Hipoclorito 13% (compra", textos[2])
        self.assertIn("Motivo: cantidad equivocada", textos[2])
        self.assertIn("Cilindro = 200 kg", textos[3])
        self.assertIn("nombre: Hipoclorito → Hipoclorito 13%; stock mínimo: 10 → 40", textos[4])
        self.assertIn("Creó el producto INS-001 Hipoclorito", textos[5])
        # Quién lo hizo y filtro por tipo
        primera = self.admin.get("/registro").json()["registro"][0]
        self.assertEqual((primera["usuario"], primera["tipo_nombre"]), ("Admin", "Proveedores"))
        self.assertEqual(len(self.registro(tipo="producto")), 3)

    def test_nunca_guarda_contrasenas(self):
        r = self.admin.post("/usuarios", json={"username": "ana", "nombre": "Ana", "clave": "secreta123", "rol": "operario"})
        ana = next(u for u in self.admin.get("/usuarios").json() if u["username"] == "ana")
        self.admin.post(f"/usuarios/{ana['id']}/clave", json={"clave": "otrasecreta9"})
        textos = " ".join(self.registro())
        self.assertIn("Puso una contraseña nueva a Ana", textos)
        self.assertNotIn("secreta", textos)

    def test_solo_el_administrador(self):
        self.assertEqual(self.op.get("/registro").status_code, 403)
        self.assertEqual(self.op.get("/registro-cambios", follow_redirects=False).headers["location"], "/")
        self.assertEqual(self.admin.get("/registro-cambios").status_code, 200)

    def test_cambio_sin_diferencias_no_se_anota(self):
        a = self.crear_producto(codigo="X-1", nombre="Sal", minimo=5)
        self.admin.put(f"/productos/{a}", json={"codigo": "X-1", "nombre": "Sal", "tipo": "insumo", "unidad": "kg",
                                                 "stock_minimo": 5})
        self.assertEqual(len(self.registro(tipo="producto")), 1)


class TestRestaurarCopia(PruebaBase):
    def lista(self):
        r = self.admin.get("/respaldos/lista")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_restaurar_vuelve_al_estado_de_la_copia(self):
        a = self.crear_producto(codigo="A", nombre="Antes de la copia")
        self.mover(a, 10)
        self.assertEqual(self.admin.post("/respaldos").status_code, 200)
        copia = self.lista()[0]
        self.assertEqual((copia["ok"], copia["productos"], copia["movimientos"]), (True, 1, 1))

        b = self.crear_producto(codigo="B", nombre="Después de la copia")
        self.mover(a, 5)

        r = self.admin.post("/respaldos/restaurar", json={"archivo": copia["archivo"], "clave": "mala"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("contraseña no es correcta", r.json()["detail"])
        self.assertEqual(self.op.post("/respaldos/restaurar", json={"archivo": copia["archivo"], "clave": CLAVE}).status_code, 403)
        r = self.admin.post("/respaldos/restaurar", json={"archivo": "../../inventario.db", "clave": CLAVE})
        self.assertEqual(r.status_code, 404)

        r = self.admin.post("/respaldos/restaurar", json={"archivo": copia["archivo"], "clave": CLAVE})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["sigue_dentro"])
        # Volvió al estado de la copia y quien restauró sigue con su sesión
        productos = self.admin.get("/productos").json()
        self.assertEqual([p["codigo"] for p in productos], ["A"])
        self.assertEqual(productos[0]["stock"], 10)
        # Se guardó el estado anterior, que se puede volver a restaurar
        previa = next(c for c in self.lista() if c["etiqueta"] == "Antes de restaurar")
        self.assertEqual(previa["productos"], 2)
        self.assertIn("Restauró la copia", self.admin.get("/registro").json()["registro"][0]["descripcion"])
        r = self.admin.post("/respaldos/restaurar", json={"archivo": previa["archivo"], "clave": CLAVE})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(sorted(p["codigo"] for p in self.admin.get("/productos").json()), ["A", "B"])
        self.assertEqual(self.stock(a), 15)

    def test_copia_danada_no_se_restaura(self):
        self.admin.post("/respaldos")
        carpeta = main.respaldo.carpeta_respaldos()
        danada = carpeta / "inventario_2000-01-01_000000.db"
        danada.write_bytes(b"esto no es una base de datos" * 100)
        self.addCleanup(danada.unlink)
        info = next(c for c in self.lista() if c["archivo"] == danada.name)
        self.assertFalse(info["ok"])
        r = self.admin.post("/respaldos/restaurar", json={"archivo": danada.name, "clave": CLAVE})
        self.assertEqual(r.status_code, 400)
        self.assertIn("dañada", r.json()["detail"])
        self.assertEqual(self.admin.get("/me").status_code, 200)
