"""Actualizaciones desde la app: paquete firmado, revisiones, preparar y cambio de carpetas con vuelta atrás."""
import base64
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from base import PROYECTO, PruebaBase
import actualizacion
import licencia
import main
import rutas_empresa  # la ruta de actualizar usa apagar_pronto desde aquí
import respaldo

sys.path.insert(0, str(PROYECTO / "herramientas"))
import construir_actualizacion  # noqa: E402
from actualizador import Actualizador  # noqa: E402

SECRETO = bytes(range(32))
PUBLICA = licencia.publica_de(SECRETO).hex()
OTRO_SECRETO = bytes(range(1, 33))


def paquete(manifiesto: dict, archivos: dict[str, bytes], secreto: bytes = SECRETO) -> bytes:
    """Arma un paquete a mano (para probar paquetes alterados)."""
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("manifiesto.json", actualizacion.manifiesto_bytes(manifiesto))
        z.writestr("firma.txt", licencia.firmar(secreto, actualizacion.manifiesto_bytes(manifiesto)).hex())
        for nombre, datos in archivos.items():
            z.writestr(nombre, datos)
    return salida.getvalue()


def base_manifiesto(version="2099.01.01.0000", **extra) -> tuple[dict, dict]:
    archivos = {"app/main.py": b"print('nueva')", "app/version.txt": version.encode()}
    m = {"producto": actualizacion.PRODUCTO, "version": version, "fecha": "01/01/2099 00:00", "novedades": "Mejoras",
         "python": f"{sys.version_info.major}.{sys.version_info.minor}", "paquetes": {},
         "archivos": {n: actualizacion.huella(d) for n, d in archivos.items()}, **extra}
    return m, archivos


class TestPaquete(PruebaBase):
    @classmethod
    def setUpClass(cls):
        cls.carpeta = Path(tempfile.mkdtemp(prefix="act_"))
        cls.ruta = construir_actualizacion.construir("Almacenes y copia externa", cls.carpeta / "a.gva",
                                                     clave=SECRETO, version="2099.01.01.1200", nombre="Alfa 2.0")
        cls.contenido = cls.ruta.read_bytes()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.carpeta, ignore_errors=True)

    def setUp(self):
        super().setUp()
        p = mock.patch.object(licencia, "CLAVE_PUBLICA", PUBLICA)
        p.start()
        self.addCleanup(p.stop)

    def subir(self, contenido: bytes, confirmar=False, cliente=None, estado=200):
        r = (cliente or self.admin).post("/actualizacion", json={
            "nombre": "a.gva", "archivo": base64.b64encode(contenido).decode(), "confirmar": confirmar})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_paquete_construido_es_valido(self):
        manifiesto, z = actualizacion.leer_paquete(self.contenido)
        self.assertEqual(manifiesto["version"], "2099.01.01.1200")
        self.assertIn("app/main.py", manifiesto["archivos"])
        self.assertIn("app/actualizador.py", manifiesto["archivos"])
        self.assertIn("app/static/index.html", manifiesto["archivos"])
        self.assertEqual(z.read("app/version.txt").decode(), "2099.01.01.1200")
        self.assertEqual(manifiesto["nombre"], "Alfa 2.0")
        self.assertEqual(z.read("app/nombre_version.txt").decode(), "Alfa 2.0")
        self.assertIsNone(actualizacion.revisar(manifiesto))              # mismo Python y paquetes
        self.assertLess(len(self.contenido), 10 * 1024 * 1024)

    def test_revisar_sin_aplicar(self):
        d = self.subir(self.contenido)
        self.assertEqual((d["nueva"], d["nombre_nuevo"], d["novedades"]),
                         ("2099.01.01.1200", "Alfa 2.0", "Almacenes y copia externa"))
        self.assertIn("copia de desarrollo", d["motivo"])                   # aquí no hay instalación
        self.assertIn("copia de desarrollo", self.subir(self.contenido, confirmar=True, estado=400)["detail"])
        self.subir(self.contenido, cliente=self.op, estado=403)

    def test_rechaza_paquetes_falsos_o_dañados(self):
        self.assertIn("no es una actualización", self.subir(b"hola", estado=400)["detail"])
        m, archivos = base_manifiesto()
        self.assertIn("firma no es válida", self.subir(paquete(m, archivos, OTRO_SECRETO), estado=400)["detail"])
        # Un archivo cambiado después de firmar
        self.assertIn("dañado", self.subir(paquete(m, {**archivos, "app/main.py": b"malicioso"}), estado=400)["detail"])
        # Un archivo de más
        self.assertIn("sobran", self.subir(paquete(m, {**archivos, "app/extra.py": b"x"}), estado=400)["detail"])
        # Rutas fuera de app/
        m2, a2 = base_manifiesto()
        a2["../fuera.py"] = b"x"
        m2["archivos"]["../fuera.py"] = actualizacion.huella(b"x")
        self.assertIn("ruta no permitida", self.subir(paquete(m2, a2), estado=400)["detail"])
        # Otro producto
        m3, a3 = base_manifiesto(producto="OtraCosa")
        self.assertIn("otro programa", self.subir(paquete(m3, a3), estado=400)["detail"])

    def test_versiones_y_componentes(self):
        m, archivos = base_manifiesto("2026.01.01.0000")
        with mock.patch.object(actualizacion, "version_actual", return_value="2026.11.18.2000"):
            self.assertIn("Ya tienes la versión", self.subir(paquete(m, archivos))["motivo"])
        m, archivos = base_manifiesto(python="2.7")
        self.assertIn("instalador completo", self.subir(paquete(m, archivos))["motivo"])
        m, archivos = base_manifiesto(paquetes={"fastapi": "0.0.1"})
        self.assertIn("fastapi", self.subir(paquete(m, archivos))["motivo"])

    def test_aplicar_en_una_instalacion(self):
        raiz = Path(tempfile.mkdtemp(prefix="instalado_"))
        self.addCleanup(shutil.rmtree, raiz, ignore_errors=True)
        (raiz / "app").mkdir()
        with mock.patch.object(actualizacion, "raiz_instalada", return_value=raiz), \
             mock.patch.object(actualizacion, "lanzar_actualizador") as lanzar, \
             mock.patch.object(rutas_empresa, "apagar_pronto") as apagar:
            d = self.subir(self.contenido, confirmar=True)
        self.assertTrue(d["reiniciando"])
        self.assertEqual((raiz / "app.nueva" / "version.txt").read_text(), "2099.01.01.1200")
        self.assertTrue((raiz / "app.nueva" / "static" / "index.html").exists())
        lanzar.assert_called_once()
        self.assertEqual(lanzar.call_args.args[3], "2099.01.01.1200")
        self.assertEqual(lanzar.call_args.args[5], "Alfa 2.0")
        self.assertEqual((raiz / "app.nueva" / "nombre_version.txt").read_text(encoding="utf-8"), "Alfa 2.0")
        apagar.assert_called_once()
        self.assertTrue(any("antes-de-la-version-2099.01.01.1200" in c.name for c in respaldo.copias()))
        self.assertIn("a la Alfa 2.0 (2099.01.01.1200)", self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_version_publica(self):
        from fastapi.testclient import TestClient
        self.assertIn("version", TestClient(main.app).get("/version").json())
        with mock.patch.object(actualizacion, "nombre_actual", return_value="Alfa 2.0"):
            self.assertEqual(TestClient(main.app).get("/version").json()["nombre"], "Alfa 2.0")
            self.assertEqual(self.admin.get("/actualizacion").json()["nombre"], "Alfa 2.0")

    def test_nombre_del_archivo(self):
        ruta = construir_actualizacion.construir("x", None, clave=SECRETO, version="2099.02.02.0000", nombre="Alfa 2.0")
        self.addCleanup(ruta.unlink)
        self.assertEqual(ruta.name, "ActualizacionInventarioGVA-Alfa-2-0-2099.02.02.0000.gva")


class TestActualizador(unittest.TestCase):
    """El cambio de carpetas y la vuelta atrás, sin abrir procesos de verdad."""

    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="raiz_"))
        self.addCleanup(shutil.rmtree, self.raiz, ignore_errors=True)
        self.datos = self.raiz / "datos"
        self.datos.mkdir()
        for carpeta, version in (("app", "1"), ("app.nueva", "2")):
            (self.raiz / carpeta).mkdir()
            (self.raiz / carpeta / "version.txt").write_text(version)
        self.act = Actualizador(self.raiz, self.datos, 8000, "2", "1", ["--servidor"], "Beta 2.0", "Alfa 1.0")
        self.act.esperar_que_termine = lambda pid: None
        self.act.apagar_actual = lambda: None
        self.abiertas = []
        self.act.abrir = lambda: self.abiertas.append((self.raiz / "app" / "version.txt").read_text())

    def estado(self):
        return json.loads((self.datos / "actualizacion.json").read_text(encoding="utf-8"))

    def test_no_cierra_un_proceso_que_no_es_el_inventario(self):
        """Auditoría: un número cambiado en servidor.pid no debe cerrar otro programa."""
        act = Actualizador(self.raiz, self.datos, 8000, "2", "1", [])
        (self.datos / "servidor.pid").write_text("4321")
        salida = b'"svchost.exe","4321","Services","0","10.000 K"\r\n'
        with mock.patch("actualizador.subprocess.run") as run:
            run.return_value = mock.Mock(stdout=salida, returncode=0)
            act.apagar_actual()
        self.assertFalse(any(c.args[0][0] == "taskkill" for c in run.call_args_list))
        salida = b'"pythonw.exe","4321","Services","0","90.000 K"\r\n'
        (self.datos / "servidor.pid").write_text("4321")
        with mock.patch("actualizador.subprocess.run") as run, mock.patch("actualizador.time.sleep"):
            run.return_value = mock.Mock(stdout=salida, returncode=0)
            act.apagar_actual()
        self.assertTrue(any(c.args[0][0] == "taskkill" for c in run.call_args_list))

    def test_el_actualizador_corre_aislado(self):
        """Auditoría: con -I, un json.py dejado en la carpeta de datos no se importa."""
        (self.raiz / "app.nueva" / "actualizador.py").write_text("# actualizador")
        with mock.patch("actualizacion.subprocess.Popen") as popen:
            actualizacion.lanzar_actualizador(self.raiz, self.datos, 8000, "2", "1")
        argv = popen.call_args.args[0]
        self.assertEqual(argv[1], "-I")
        self.assertNotIn("-E", argv)

    def test_actualiza(self):
        self.act.responde_con = lambda version, segundos=120: version == "2"
        self.assertTrue(self.act.ejecutar(123))
        self.assertEqual((self.raiz / "app" / "version.txt").read_text(), "2")
        self.assertEqual((self.raiz / "app.anterior" / "version.txt").read_text(), "1")
        self.assertFalse((self.raiz / "app.nueva").exists())
        self.assertEqual(self.estado()["resultado"], "ok")
        self.assertEqual((self.estado()["nombre"], self.estado()["nombre_anterior"]), ("Beta 2.0", "Alfa 1.0"))
        self.assertEqual(self.abiertas, ["2"])

    def test_vuelve_a_la_anterior_si_no_arranca(self):
        self.act.responde_con = lambda version, segundos=120: version == "1"
        self.assertFalse(self.act.ejecutar(123))
        self.assertEqual((self.raiz / "app" / "version.txt").read_text(), "1")
        self.assertEqual((self.raiz / "app.fallida" / "version.txt").read_text(), "2")
        self.assertEqual(self.estado()["resultado"], "error")
        self.assertIn("se volvió automáticamente a la anterior", self.estado()["detalle"])
        self.assertEqual(self.abiertas, ["2", "1"])
        self.assertIn("no respondió", (self.datos / "actualizacion.log").read_text(encoding="utf-8"))

    def test_si_la_tarea_no_abre_nada_lo_abre_directamente(self):
        """30/11/2026: Windows aceptó «arrancar la tarea» pero no lanzó nada; el inventario quedó apagado."""
        act = Actualizador(self.raiz, self.datos, 8000, "2", "1", ["--servidor"])
        act.arrancando = lambda segundos: False
        with mock.patch("actualizador.subprocess.run") as run, mock.patch("actualizador.subprocess.Popen") as popen:
            run.return_value = mock.Mock(returncode=0, stdout=b"")
            act.abrir()
        self.assertTrue(popen.called)
        self.assertIn("--servidor", popen.call_args.args[0])
        self.assertIn("se abre directamente", (self.datos / "actualizacion.log").read_text(encoding="utf-8"))

    def test_si_la_tarea_lo_abre_no_abre_otro(self):
        act = Actualizador(self.raiz, self.datos, 8000, "2", "1", ["--servidor"])
        act.arrancando = lambda segundos: True
        with mock.patch("actualizador.subprocess.run") as run, mock.patch("actualizador.subprocess.Popen") as popen:
            run.return_value = mock.Mock(returncode=0, stdout=b"")
            act.abrir()
        self.assertFalse(popen.called)

    def test_borra_el_numero_de_proceso_del_inventario_apagado(self):
        """El inventario se apaga con os._exit y deja servidor.pid: el programa nuevo no debe tomarlo por otro."""
        (self.datos / "servidor.pid").write_text("123")
        self.act.responde_con = lambda version, segundos=120: version == "2"
        self.act.ejecutar(123)
        self.assertFalse((self.datos / "servidor.pid").exists())

    def test_dice_por_que_no_arranco(self):
        log = self.datos / "servidor.log"
        log.write_text("[30/11/2026 20:13] --- arranca el inventario en el puerto 8000 ---\n", encoding="utf-8")
        self.act.responde_con = lambda version, segundos=120: False
        self.act.ejecutar(123)                              # la versión nueva no escribió nada: Windows no la abrió
        self.assertIn("Windows no llegó a abrir el programa nuevo", self.estado()["detalle"])
        self.assertIn("reinicia el equipo", self.estado()["detalle"])   # la anterior tampoco respondió

        self.act.marcar_registro()
        with open(log, "a", encoding="utf-8") as f:
            f.write("[01/12/2026 10:00] --- arranca el inventario en el puerto 8000 ---\n"
                    "[01/12/2026 10:00] El inventario se detuvo por un error: ImportError('x')\n")
        self.assertEqual(self.act.motivo(), "El programa nuevo se abrió, pero se detuvo por un error.")

    def test_sin_carpeta_nueva_no_toca_nada(self):
        shutil.rmtree(self.raiz / "app.nueva")
        self.assertFalse(self.act.ejecutar(123))
        self.assertEqual((self.raiz / "app" / "version.txt").read_text(), "1")
        self.assertEqual(self.estado()["resultado"], "error")
        self.assertEqual(self.abiertas, ["1"])
