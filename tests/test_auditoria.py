"""Regresiones de la auditoría de seguridad (noviembre 2026): cada prueba reproduce un hallazgo corregido."""
from unittest import mock

from starlette.websockets import WebSocketDisconnect

from base import CLAVE, PruebaBase, SessionLocal, TestClient, main
import rutas_cuentas  # el inicio de sesión usa verificar_clave desde aquí
from models import IntentoFallido, Sesion


def contar(modelo):
    with SessionLocal() as db:
        return db.query(modelo).count()


def cliente_desde(ip):
    return TestClient(main.app, client=(ip, 50000))


class TestBloqueoDeLogin(PruebaBase):
    def fallar(self, cliente, username="adm", veces=1):
        return [cliente.post("/login", json={"username": username, "clave": "mala-clave"}).status_code
                for _ in range(veces)]

    def test_otro_equipo_no_bloquea_al_dueno(self):
        atacante = cliente_desde("10.0.0.66")
        self.assertEqual(self.fallar(atacante, "ADM ", 6), [401] * 5 + [429])
        # El admin, desde su equipo, sigue entrando con su contraseña
        r = cliente_desde("10.0.0.10").post("/login", json={"username": "adm", "clave": CLAVE})
        self.assertEqual(r.status_code, 200, r.text)

    def test_un_equipo_no_llega_al_tope_del_usuario(self):
        atacante = cliente_desde("10.0.0.66")
        self.fallar(atacante, "adm", 40)
        # Los intentos bloqueados no se guardan: ese equipo deja solo 5
        self.assertEqual(contar(IntentoFallido), 5)

    def test_muchos_equipos_si_bloquean_al_usuario(self):
        for i in range(7):
            self.fallar(cliente_desde(f"10.0.1.{i}"), "adm", 5)
        r = cliente_desde("10.0.0.10").post("/login", json={"username": "adm", "clave": CLAVE})
        self.assertEqual(r.status_code, 429)

    def test_el_intento_se_anota_antes_de_revisar_la_clave(self):
        # Así varios intentos a la vez ya ven a los anteriores y no se saltan el límite
        vistos = []

        def verificar(clave, hash_):
            vistos.append(contar(IntentoFallido))
            return False

        with mock.patch.object(rutas_cuentas, "verificar_clave", verificar):
            self.fallar(cliente_desde("10.0.0.66"), "op", 1)
        self.assertEqual(vistos, [1])

    def test_contrasena_nueva_quita_el_bloqueo(self):
        equipo = cliente_desde("10.0.0.20")
        self.fallar(equipo, "op", 6)
        self.assertEqual(equipo.post("/login", json={"username": "op", "clave": CLAVE}).status_code, 429)
        op_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "op")
        self.assertEqual(self.admin.post(f"/usuarios/{op_id}/clave", json={"clave": "nuevaclave99"}).status_code, 200)
        self.assertEqual(equipo.post("/login", json={"username": "op", "clave": "nuevaclave99"}).status_code, 200)


class TestWebSocket(PruebaBase):
    def test_sesion_cerrada_deja_de_recibir_avisos(self):
        p = self.crear_producto()
        with self.op.websocket_connect("/ws") as ws:
            self.mover(p, 3)
            self.assertEqual(ws.receive_json()["evento"], "stock_cambiado")
            self.op.post("/logout")
            self.mover(p, 2)
            with self.assertRaises(WebSocketDisconnect) as cierre:
                ws.receive_json()
            self.assertEqual(cierre.exception.code, 1008)

    def test_usuario_desactivado_deja_de_recibir_avisos(self):
        p = self.crear_producto()
        op_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "op")
        with self.op.websocket_connect("/ws") as ws:
            self.admin.post(f"/usuarios/{op_id}/alternar")
            self.mover(p, 3)
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()

    def test_rechaza_otro_origen(self):
        with self.assertRaises(WebSocketDisconnect) as cierre:
            with self.op.websocket_connect("/ws", headers={"origin": "http://otro.example"}) as ws:
                ws.receive_json()
        self.assertEqual(cierre.exception.code, 1008)
        # La propia app (mismo host) sí se conecta
        with self.op.websocket_connect("/ws", headers={"origin": "http://testserver"}):
            pass


class TestRestaurarCierraSesiones(PruebaBase):
    def test_sesion_revocada_no_revive(self):
        self.assertEqual(self.admin.post("/respaldos").status_code, 200)
        copia = self.admin.get("/respaldos/lista").json()[0]
        op_id = next(u["id"] for u in self.admin.get("/usuarios").json() if u["username"] == "op")
        self.admin.post(f"/usuarios/{op_id}/clave", json={"clave": "nuevaclave99"})
        self.assertEqual(self.op.get("/productos").status_code, 401)
        r = self.admin.post("/respaldos/restaurar", json={"archivo": copia["archivo"], "clave": CLAVE})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["sigue_dentro"])
        self.assertEqual(self.op.get("/productos").status_code, 401)
        self.assertEqual(self.admin.get("/productos").status_code, 200)
        self.assertEqual(contar(Sesion), 1)


class TestAnularSobreDesactivados(PruebaBase):
    def ultimo(self, motivo):
        return next(m for m in self.movimientos() if m["motivo"] == motivo)["id"]

    def test_producto_desactivado(self):
        p = self.crear_producto()
        self.mover(p, 5)
        self.mover(p, -5, "venta", cliente=self.op)
        venta = self.ultimo("venta")
        self.assertEqual(self.admin.post(f"/productos/{p}/activo", json={"activo": False}).status_code, 200)
        r = self.op.post(f"/movimientos/{venta}/anular", json={"motivo": "me equivoqué"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("desactivado", r.json()["detail"])

    def test_almacen_desactivado(self):
        a = self.admin.post("/almacenes", json={"nombre": "Bodega A"}).json()["id"]
        b = self.admin.post("/almacenes", json={"nombre": "Bodega B"}).json()["id"]
        p = self.crear_producto()
        r = self.admin.post(f"/productos/{p}/movimientos", json={"cantidad": 10, "motivo": "compra", "almacen_id": a})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.op.post(f"/productos/{p}/traslados", json={"cantidad": 10, "desde_id": a, "hacia_id": b})
        self.assertEqual(r.status_code, 200, r.text)
        salida = self.ultimo("traslado a Bodega B")
        self.assertEqual(self.admin.post(f"/almacenes/{a}/activo", json={"activo": False}).status_code, 200)
        r = self.op.post(f"/movimientos/{salida}/anular", json={"motivo": "me equivoqué"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Bodega A", r.json()["detail"])


class TestMismoOrigen(PruebaBase):
    """Auditoría (segunda tanda): un formulario de otra página del mismo equipo no puede usar la sesión."""

    def operario(self):
        return next(u for u in self.admin.get("/usuarios").json() if u["rol"] != "admin")

    def test_rechaza_formulario_de_otro_puerto(self):
        uid = self.operario()["id"]
        r = self.admin.post(f"/usuarios/{uid}/alternar", headers={"Origin": "http://testserver:9000",
                                                                   "Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.operario()["activo"])
        self.assertEqual(self.admin.post("/respaldos", headers={"Origin": "null"}).status_code, 403)
        r = self.admin.post("/respaldos", headers={"Sec-Fetch-Site": "same-site"})
        self.assertEqual(r.status_code, 403)

    def test_la_propia_pagina_sigue_funcionando(self):
        uid = self.operario()["id"]
        r = self.admin.post(f"/usuarios/{uid}/alternar", headers={"Origin": "http://testserver",
                                                                   "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(self.operario()["activo"])
        self.assertEqual(self.admin.get("/usuarios", headers={"Origin": "http://otro:9000"}).status_code, 200)  # leer, sí


class TestCabecerasDeSeguridad(PruebaBase):
    def test_paginas_y_api_las_llevan(self):
        for ruta in ("/", "/historial", "/productos", "/recursos/app.css"):
            with self.subTest(ruta=ruta):
                h = self.admin.get(ruta).headers
                self.assertIn("frame-ancestors 'none'", h["content-security-policy"])
                self.assertIn("script-src 'self'", h["content-security-policy"])
                script_src = next(d for d in h["content-security-policy"].split("; ") if d.startswith("script-src"))
                self.assertEqual(script_src, "script-src 'self'")                   # sin código dentro de las páginas
                self.assertNotIn("*", h["content-security-policy"])                  # nada de «cualquier sitio»
                self.assertEqual(h["x-content-type-options"], "nosniff")
                self.assertEqual(h["x-frame-options"], "DENY")

    def test_lo_en_vivo_solo_al_mismo_equipo(self):
        csp = self.admin.get("/", headers={"host": "inventario.local:8000"}).headers["content-security-policy"]
        self.assertIn("ws://inventario.local:8000", csp)


class TestCostoDeReceta(PruebaBase):
    def test_produccion_diminuta_no_cambia_el_costo(self):
        nuevo = lambda **d: self.admin.post("/productos", json=d).json()["id"]
        insumo = nuevo(codigo="I", nombre="Insumo", unidad="kg", costo=10)
        pt = nuevo(codigo="PT", nombre="Terminado", tipo="terminado")
        self.mover(insumo, 100)
        self.admin.put(f"/productos/{pt}/receta", json={"rinde": 1, "insumos": [{"insumo_id": insumo, "cantidad": 1}]})
        for cantidad in (1, 0.00005, 0.000149):
            self.mover(pt, cantidad, "producción terminada", cliente=self.op)
            self.assertAlmostEqual(self.producto(pt)["costo"], 10)
