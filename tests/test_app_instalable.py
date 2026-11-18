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

    def test_acceso_directo_para_pcs(self):
        r = self.op.get("/acceso-pc", headers={"host": "192.168.1.50:8000"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        texto = r.content.decode("ascii")
        self.assertIn('set "URL=http://192.168.1.50:8000/"', texto)
        self.assertIn("--app=", texto)
        self.assertIn("\r\n", texto)
        self.assertEqual(TestClient(main.app).get("/acceso-pc").status_code, 401)   # hay que haber entrado

    def test_arrancador_no_se_cae_con_un_proceso_que_ya_no_existe(self):
        # Windows responde con tildes ("INFORMACIÓN"): antes esto tumbaba el arranque sin aviso
        import arrancar
        self.assertFalse(arrancar.es_python(999_999_9))

    def test_modo_servidor_usa_programdata_y_no_muestra_ventanas(self):
        import os, tempfile
        from pathlib import Path
        from unittest import mock
        import arrancar
        with tempfile.TemporaryDirectory() as carpeta, mock.patch.dict(os.environ, {"ProgramData": carpeta}, clear=False):
            for var in ("INVENTARIO_DATOS", "INVENTARIO_DB", "INVENTARIO_CORREO", "INVENTARIO_RESPALDOS"):
                os.environ.pop(var, None)
            datos = arrancar.preparar_carpetas(instalado=False, servidor=True)
            self.assertEqual(datos, Path(carpeta) / "InventarioGVA" / "datos")
            self.assertEqual(os.environ["INVENTARIO_DB"], str(datos / "inventario.db"))
            self.assertEqual(os.environ["INVENTARIO_RESPALDOS"], str(datos / "respaldos"))
            self.assertEqual((os.environ["INVENTARIO_LICENCIA"], os.environ["INVENTARIO_SIN_AVISOS"]), ("1", "1"))
