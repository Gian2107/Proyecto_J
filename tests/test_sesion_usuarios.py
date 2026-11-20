"""Inicio de sesión, bloqueo por intentos, permisos y gestión de usuarios."""
from datetime import datetime, timedelta

from base import CLAVE, PruebaBase, SessionLocal, TestClient, main
from models import IntentoFallido, Sesion


class TestInicioDeSesion(PruebaBase):
    def test_clave_incorrecta(self):
        r = TestClient(main.app).post("/login", json={"username": "adm", "clave": "mala"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["detail"], "Usuario o contraseña incorrectos")

    def test_usuario_sin_distinguir_mayusculas(self):
        r = TestClient(main.app).post("/login", json={"username": "  ADM ", "clave": CLAVE})
        self.assertEqual(r.status_code, 200)

    def test_sin_sesion_no_hay_datos(self):
        self.assertEqual(TestClient(main.app).get("/productos").status_code, 401)

    def test_bloqueo_tras_5_intentos_y_queda_guardado(self):
        cliente = TestClient(main.app)
        for _ in range(5):
            cliente.post("/login", json={"username": "adm", "clave": "mala"})
        # Ni con la clave correcta, y aunque sea otro cliente (como tras reiniciar el servidor)
        r = TestClient(main.app).post("/login", json={"username": "adm", "clave": CLAVE})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(SessionLocal().query(IntentoFallido).count(), 5)

    def test_bloqueo_vence_a_los_10_minutos(self):
        for _ in range(5):
            TestClient(main.app).post("/login", json={"username": "adm", "clave": "mala"})
        for intento in self.db.query(IntentoFallido):
            intento.fecha = datetime.now() - timedelta(minutes=11)
        self.db.commit()
        self.entrar("adm")
        self.assertEqual(SessionLocal().query(IntentoFallido).count(), 0)

    def test_sesiones_vencidas_se_borran(self):
        self.db.add(Sesion(token="vieja", usuario_id=1, creada=datetime.now() - timedelta(days=2)))
        self.db.commit()
        self.entrar("adm")
        self.assertIsNone(SessionLocal().get(Sesion, "vieja"))

    def poner_actividad(self, cliente, hace: timedelta, creada: timedelta | None = None):
        """Mueve en el tiempo la sesión de un cliente (como si hubiera pasado ese rato)."""
        with SessionLocal() as db:
            s = db.get(Sesion, cliente.cookies.get(main.COOKIE))
            s.ultima_actividad = datetime.now() - hace
            if creada is not None:
                s.creada = datetime.now() - creada
            db.commit()

    def test_se_cierra_tras_15_minutos_sin_uso(self):
        self.assertEqual(self.admin.get("/me").json()["inactividad_minutos"], 15)
        self.poner_actividad(self.op, timedelta(minutes=16))
        self.assertEqual(self.op.get("/productos").status_code, 401)
        with SessionLocal() as db:                                    # y la sesión se borra
            self.assertIsNone(db.get(Sesion, self.op.cookies.get(main.COOKIE)))

    def test_usarla_la_mantiene_abierta(self):
        # 10 minutos sin uso: sigue, y el pedido renueva la actividad
        self.poner_actividad(self.op, timedelta(minutes=10), creada=timedelta(hours=2))
        self.assertEqual(self.op.get("/productos").status_code, 200)
        with SessionLocal() as db:
            s = db.get(Sesion, self.op.cookies.get(main.COOKIE))
            self.assertLess(datetime.now() - s.ultima_actividad, timedelta(seconds=5))
        # 10 minutos más: ya van 20 desde el inicio, pero solo 10 sin uso
        self.poner_actividad(self.op, timedelta(minutes=10))
        self.assertEqual(self.op.get("/productos").status_code, 200)

    def test_maximo_12_horas_aunque_se_use(self):
        self.poner_actividad(self.op, timedelta(minutes=1), creada=timedelta(hours=13))
        self.assertEqual(self.op.get("/productos").status_code, 401)

    def test_sesiones_inactivas_se_borran_al_entrar(self):
        self.db.add(Sesion(token="quieta", usuario_id=1, creada=datetime.now() - timedelta(hours=1),
                           ultima_actividad=datetime.now() - timedelta(minutes=30)))
        self.db.commit()
        self.entrar("adm")
        self.assertIsNone(SessionLocal().get(Sesion, "quieta"))

    def test_usuario_desactivado_no_entra(self):
        op_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "op")
        self.admin.post(f"/usuarios/{op_id}/alternar")
        r = TestClient(main.app).post("/login", json={"username": "op", "clave": CLAVE})
        self.assertEqual(r.status_code, 401)
        # Y la sesión que ya tenía deja de servir
        self.assertEqual(self.op.get("/productos").status_code, 401)


class TestPermisos(PruebaBase):
    def test_operario_no_hace_tareas_de_administrador(self):
        prod = self.crear_producto()
        prohibidos = [
            ("post", "/productos", {"codigo": "X", "nombre": "X"}),
            ("put", f"/productos/{prod}", {"codigo": "X", "nombre": "X"}),
            ("post", f"/productos/{prod}/activo", {"activo": False}),
            ("get", "/usuarios", None),
            ("post", "/usuarios", {"username": "x", "nombre": "X", "clave": CLAVE}),
            ("post", "/conteo", {"lineas": [{"producto_id": prod, "contado": 1, "esperado": 0}]}),
            ("get", "/respaldos", None),
        ]
        for metodo, url, datos in prohibidos:
            with self.subTest(url=url, metodo=metodo):
                r = getattr(self.op, metodo)(url, json=datos) if datos else getattr(self.op, metodo)(url)
                self.assertEqual(r.status_code, 403)

    def test_operario_si_registra_movimientos(self):
        prod = self.crear_producto()
        self.mover(prod, 5, cliente=self.op)
        self.assertEqual(self.stock(prod), 5)


class TestUsuarios(PruebaBase):
    def test_crear_validaciones(self):
        casos = {
            "con espacio": ({"username": "a b", "nombre": "X", "clave": CLAVE}, 400),
            "clave corta": ({"username": "nuevo", "nombre": "X", "clave": "corta"}, 400),
            "repetido": ({"username": "op", "nombre": "X", "clave": CLAVE}, 400),
            "rol inválido": ({"username": "nuevo", "nombre": "X", "clave": CLAVE, "rol": "jefe"}, 400),
            "usuario largo": ({"username": "x" * 60, "nombre": "X", "clave": CLAVE}, 422),
            "correcto": ({"username": "nuevo", "nombre": "Nuevo", "clave": CLAVE}, 200),
        }
        for nombre, (datos, estado) in casos.items():
            with self.subTest(nombre):
                self.assertEqual(self.admin.post("/usuarios", json=datos).status_code, estado)

    def test_editar_y_entrar_con_usuario_nuevo(self):
        op_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "op")
        r = self.admin.put(f"/usuarios/{op_id}", json={"username": " Ana.T ", "nombre": "Ana", "rol": "admin"})
        self.assertEqual(r.json()["username"], "ana.t")
        self.entrar("ana.t")
        # El cambio de rol aplica al instante en la sesión que ya tenía
        self.assertEqual(self.op.get("/usuarios").status_code, 200)

    def test_admin_no_se_quita_su_rol(self):
        adm_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "adm")
        r = self.admin.put(f"/usuarios/{adm_id}", json={"username": "adm", "nombre": "Admin", "rol": "operario"})
        self.assertEqual(r.status_code, 400)

    def test_cambiar_mi_clave(self):
        r = self.op.post("/me/clave", json={"actual": "mala", "nueva": "otraclave1"})
        self.assertEqual(r.status_code, 400)
        r = self.op.post("/me/clave", json={"actual": CLAVE, "nueva": "otraclave1"})
        self.assertEqual(r.status_code, 200)
        self.entrar("op", "otraclave1")
        r = TestClient(main.app).post("/login", json={"username": "op", "clave": CLAVE})
        self.assertEqual(r.status_code, 401)
