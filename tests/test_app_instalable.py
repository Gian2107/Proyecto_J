"""La app se puede agregar a la pantalla de inicio del celular."""
import json

from base import PruebaBase, TestClient, main


class TestAppInstalable(PruebaBase):
    def test_manifiesto_e_iconos(self):
        cliente = TestClient(main.app)   # sin sesión: el celular los pide antes de entrar
        r = cliente.get("/manifest.json")
        self.assertEqual(r.status_code, 200)
        manifiesto = json.loads(r.content)
        self.assertEqual((manifiesto["short_name"], manifiesto["display"]), ("Inventario GVA", "standalone"))
        for icono in manifiesto["icons"]:
            with self.subTest(icono["src"]):
                self.assertEqual(cliente.get(icono["src"]).status_code, 200)
        self.assertEqual(cliente.get("/marca/icono/180").status_code, 200)
        self.assertEqual(cliente.get("/favicon.ico").status_code, 200)

    def test_service_worker_en_la_raiz(self):
        r = TestClient(main.app).get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r.headers["content-type"])
        self.assertIn("sin-conexion.html", r.text)
        self.assertEqual(TestClient(main.app).get("/recursos/sin-conexion.html").status_code, 200)

    def test_todas_las_paginas_enlazan_el_manifiesto(self):
        for pagina in ("/login", "/", "/historial", "/reportes", "/resumen", "/admin", "/conteo", "/compras"):
            with self.subTest(pagina):
                r = self.admin.get(pagina)
                self.assertEqual(r.status_code, 200)
                self.assertIn('rel="manifest"', r.text)
                self.assertIn('rel="apple-touch-icon"', r.text)

    def test_el_navegador_revisa_si_hay_version_nueva(self):
        # Sin esto, tras una actualización el navegador podía seguir usando un app.js viejo
        cliente = TestClient(main.app)
        for ruta in ("/recursos/app.js", "/recursos/app.css", "/login"):
            with self.subTest(ruta):
                self.assertEqual(cliente.get(ruta).headers["cache-control"], "no-cache")

    def test_direccion_para_celulares(self):
        r = self.admin.get("/red")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["esta_pc"].startswith("http://localhost"))
        self.assertEqual(self.op.get("/red").status_code, 403)
