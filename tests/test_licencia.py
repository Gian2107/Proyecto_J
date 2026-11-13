"""Licencias firmadas: activación, PC, demostración y nombre/RUC fijos."""
import os
from datetime import date, timedelta
from unittest import mock

from base import PruebaBase, TestClient, main
import licencia

SECRETO = bytes(range(32))                    # clave privada solo para pruebas
PUBLICA = licencia.publica_de(SECRETO).hex()


def clave(**datos):
    return licencia.crear_clave(SECRETO, {"empresa": "Clorandina S.A.C.", "ruc": "20123456789",
                                          "emitida": date.today().isoformat(), **datos})


class TestLicencia(PruebaBase):
    def setUp(self):
        super().setUp()
        for parche in (mock.patch.object(licencia, "CLAVE_PUBLICA", PUBLICA),
                       mock.patch.dict(os.environ, {"INVENTARIO_EQUIPO": "pc-de-pruebas"})):
            parche.start()
            self.addCleanup(parche.stop)
        self.limpiar()
        self.addCleanup(self.limpiar)

    def limpiar(self):
        licencia.ARCHIVO.unlink(missing_ok=True)
        licencia._cache.clear()

    def exigir(self):
        parche = mock.patch.dict(os.environ, {"INVENTARIO_LICENCIA": "1"})
        parche.start()
        self.addCleanup(parche.stop)

    def test_firma_rfc8032(self):
        s = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        self.assertEqual(licencia.publica_de(s).hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        self.assertTrue(licencia.firmar(s, b"").hex().startswith("e5564300c360ac729086e2cc806e828a"))

    def test_claves_validas_e_invalidas(self):
        self.assertEqual(licencia.leer_clave(clave())["empresa"], "Clorandina S.A.C.")
        self.assertEqual(licencia.leer_clave("  " + clave()[:40] + "\n" + clave()[40:])["ruc"], "20123456789")  # pegada en 2 líneas
        prefijo, datos, firma = clave().split(".")
        cambiada = f"{prefijo}.{licencia._b64(b'{\"empresa\":\"Otra\",\"ruc\":\"\"}')}.{firma}"
        malas = {
            cambiada: "fue modificada",
            "hola": "no es una clave",
            clave(equipo="AAAA-BBBB-CCCC"): "otra computadora",
            clave(vence=(date.today() - timedelta(days=1)).isoformat()): "venció",
            licencia.crear_clave(bytes(32), {"empresa": "Pirata"}): "fue modificada",   # firmada con otra clave
        }
        for texto, mensaje in malas.items():
            with self.subTest(mensaje):
                with self.assertRaises(licencia.LicenciaInvalida) as e:
                    licencia.leer_clave(texto)
                self.assertIn(mensaje, str(e.exception))
        # Atada a esta PC y demo vigente: sí
        self.assertTrue(licencia.leer_clave(clave(equipo=licencia.codigo_equipo(),
                                                  vence=(date.today() + timedelta(days=5)).isoformat())))

    def test_la_copia_de_desarrollo_no_la_exige(self):
        self.assertEqual(self.admin.get("/productos").status_code, 200)
        self.assertFalse(self.admin.get("/licencia").json()["requerida"])

    def test_instalada_sin_licencia_solo_deja_activar(self):
        self.exigir()
        r = self.admin.get("/", headers={"accept": "text/html"}, follow_redirects=False)
        self.assertEqual(r.headers["location"], "/activar")
        r = self.admin.get("/productos")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Falta activar", r.json()["detail"])
        publico = TestClient(main.app)
        for libre in ("/activar", "/licencia", "/marca", "/manifest.json", "/recursos/app.css"):
            with self.subTest(libre):
                self.assertEqual(publico.get(libre).status_code, 200)
        self.assertEqual(publico.post("/licencia", json={"clave": "mala"}).status_code, 400)
        r = publico.post("/licencia", json={"clave": clave()})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["valida"])
        self.assertEqual(self.admin.get("/productos").status_code, 200)

    def test_nombre_y_ruc_vienen_de_la_licencia(self):
        self.exigir()
        TestClient(main.app).post("/licencia", json={"clave": clave()})
        self.assertEqual(TestClient(main.app).get("/marca").json()["nombre"], "Clorandina S.A.C.")
        r = self.admin.put("/empresa", json={"nombre": "Otra Empresa", "ruc": "20999999999", "telefono": "555"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["nombre"], r.json()["ruc"], r.json()["telefono"]), ("Clorandina S.A.C.", "20123456789", "555"))

    def test_cambiar_una_licencia_activa_es_del_administrador(self):
        self.exigir()
        demo = clave(vence=(date.today() + timedelta(days=10)).isoformat())
        TestClient(main.app).post("/licencia", json={"clave": demo})
        estado = self.admin.get("/licencia").json()
        self.assertEqual((estado["vence"] is not None, estado["dias_restantes"]), (True, 10))
        self.assertEqual(self.op.post("/licencia", json={"clave": clave()}).status_code, 403)
        self.assertEqual(TestClient(main.app).post("/licencia", json={"clave": clave()}).status_code, 403)
        r = self.admin.post("/licencia", json={"clave": clave()})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["vence"])
        self.assertIn("Activó la licencia de Clorandina", self.admin.get("/registro").json()["registro"][0]["descripcion"])
