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

    def test_el_instalador_lleva_todo_el_codigo(self):
        """Cada módulo que importa la app va en el instalador y en la actualización (antes era una lista a mano)."""
        import ast
        import sys
        from base import PROYECTO
        sys.path.insert(0, str(PROYECTO / "herramientas"))
        import construir_instalador
        propios = {p.stem for p in PROYECTO.glob("*.py")}
        incluidos = {n.removesuffix(".py") for n in construir_instalador.ARCHIVOS_APP}
        for archivo in PROYECTO.glob("*.py"):
            for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
                nombres = ([a.name for a in nodo.names] if isinstance(nodo, ast.Import)
                           else [nodo.module] if isinstance(nodo, ast.ImportFrom) and nodo.module else [])
                for nombre in nombres:
                    if nombre in propios:
                        self.assertIn(nombre, incluidos, f"{archivo.name} importa {nombre}, que no va en el instalador")
        self.assertIn("nucleo", incluidos)
        self.assertIn("rutas_movimientos", incluidos)

    def test_carpeta_de_datos_solo_para_sistema_y_administradores(self):
        """Auditoría: sin heredar los permisos de ProgramData (Usuarios podía leer la base y crear archivos)."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        import arrancar
        with tempfile.TemporaryDirectory() as carpeta, mock.patch.object(arrancar.os, "name", "nt"), \
                mock.patch.object(arrancar.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"", stderr=b"")
            self.assertTrue(arrancar.proteger_carpeta(Path(carpeta)))
        primero, segundo = (c.args[0] for c in run.call_args_list)
        self.assertEqual(primero[:3], ["icacls", carpeta, "/inheritance:r"])
        self.assertIn("*S-1-5-18:(OI)(CI)F", primero)          # cuenta del sistema
        self.assertIn("*S-1-5-32-544:(OI)(CI)F", primero)      # administradores
        self.assertFalse(any("S-1-5-32-545" in a or "Usuarios" in a or "Users" in a for a in primero[2:]))
        self.assertEqual(segundo[2:4], ["/reset", "/T"])

    def test_modo_servidor_usa_programdata_y_no_muestra_ventanas(self):
        import os, tempfile
        from pathlib import Path
        from unittest import mock
        import arrancar
        with tempfile.TemporaryDirectory() as carpeta, mock.patch.dict(os.environ, {"ProgramData": carpeta}, clear=False), \
                mock.patch.object(arrancar, "proteger_carpeta") as proteger:
            for var in ("INVENTARIO_DATOS", "INVENTARIO_DB", "INVENTARIO_CORREO", "INVENTARIO_RESPALDOS"):
                os.environ.pop(var, None)
            datos = arrancar.preparar_carpetas(instalado=False, servidor=True)
            self.assertEqual(datos, Path(carpeta) / "InventarioGVA" / "datos")
            proteger.assert_called_once_with(Path(carpeta) / "InventarioGVA")   # auditoría: permisos propios
            self.assertEqual(os.environ["INVENTARIO_DB"], str(datos / "inventario.db"))
            self.assertEqual(os.environ["INVENTARIO_RESPALDOS"], str(datos / "respaldos"))
            self.assertEqual((os.environ["INVENTARIO_LICENCIA"], os.environ["INVENTARIO_SIN_AVISOS"]), ("1", "1"))
