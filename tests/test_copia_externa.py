"""Copia fuera del equipo: configurar, copiar, fallar (USB desconectado), reintentar y avisar."""
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from base import PruebaBase
import correo
import main
import respaldo


class TestCopiaExterna(PruebaBase):
    def setUp(self):
        super().setUp()
        respaldo.ruta_externa().unlink(missing_ok=True)
        self.addCleanup(respaldo.ruta_externa().unlink, missing_ok=True)
        self.usb = Path(tempfile.mkdtemp(prefix="usb_"))
        self.addCleanup(shutil.rmtree, self.usb, ignore_errors=True)

    def configurar(self, carpeta, estado=200):
        r = self.admin.put("/respaldos/externa", json={"carpeta": str(carpeta)})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_sin_configurar(self):
        r = self.admin.get("/respaldos").json()
        self.assertEqual(r["externa"]["carpeta"], "")
        self.assertIsNone(r["externa"]["error"])
        self.assertEqual(self.op.get("/respaldos").status_code, 403)

    def test_configurar_hace_la_primera_copia(self):
        destino = self.usb / "Copias inventario"            # se crea si no existe
        r = self.configurar(destino)
        self.assertEqual(r["externa"]["carpeta"], str(destino))
        self.assertIsNotNone(r["externa"]["ultimo_ok"])
        self.assertIsNone(r["externa"]["error"])
        self.assertEqual(len(respaldo.copias(destino)), 1)
        self.assertEqual(list(destino.glob("*.parcial")), [])
        registro = self.admin.get("/registro").json()["registro"][0]["descripcion"]
        self.assertIn("Configuró la copia fuera del equipo", registro)
        # Cada copia manual también se duplica afuera
        self.admin.post("/respaldos")
        self.assertEqual(len(respaldo.copias(destino)), 2)
        self.assertEqual(self.op.put("/respaldos/externa", json={"carpeta": str(destino)}).status_code, 403)

    def test_carpetas_que_no_sirven(self):
        self.assertIn("ruta completa", self.configurar("Copias", 400)["detail"])
        self.assertEqual(self.configurar("  ")["externa"]["carpeta"], "")          # vacía = quitar
        libre = next((f"{l}:\\" for l in "QRSTUVWXYZ" if not Path(f"{l}:\\").exists()), None)
        if libre:
            self.assertIn("¿Está conectado", self.configurar(libre + "Copias", 400)["detail"])
        self.assertIn("misma carpeta", self.configurar(respaldo.carpeta_respaldos(), 400)["detail"])

    def test_no_acepta_carpetas_de_windows(self):
        """Auditoría: en modo servidor la app es la cuenta del sistema; no escribe donde no debe."""
        sistema = Path(self.usb) / "Windows"
        programas = Path(self.usb) / "Program Files"
        datos = Path(self.usb) / "ProgramData"
        with mock.patch.dict("os.environ", {"SystemRoot": str(sistema), "ProgramFiles": str(programas),
                                            "ProgramData": str(datos), "SystemDrive": "Q:"}):
            for carpeta in (sistema / "System32" / "gva-prueba", programas / "Copias", datos, "Q:\\"):
                with self.subTest(carpeta=carpeta):
                    self.assertIn("carpeta de Windows", self.configurar(carpeta, 400)["detail"])
                    self.assertFalse(Path(str(carpeta)).exists() and Path(str(carpeta)) != datos)
        self.assertEqual(respaldo.leer_externa()["carpeta"], "")

    def test_al_podar_no_borra_archivos_ajenos(self):
        """Auditoría: solo se borran copias con el nombre exacto que pone la app."""
        destino = self.usb / "Copias"
        destino.mkdir()
        ajenos = [destino / f"inventario_ajeno_{i}.db" for i in range(3)] + [destino / "inventario_final.db"]
        for a in ajenos:
            a.write_text("de otra persona")
        with mock.patch.object(respaldo, "CONSERVAR", 1):
            self.configurar(destino)
            self.admin.post("/respaldos")
        self.assertTrue(all(a.exists() for a in ajenos))
        self.assertEqual(len(respaldo.copias(destino)), 1)

    def test_usb_desconectado_y_reintento(self):
        destino = self.usb / "Copias"
        self.configurar(destino)
        shutil.rmtree(destino)                                  # se desconectó el USB
        r = self.admin.post("/respaldos")
        self.assertEqual(r.status_code, 200)                    # la copia local se hizo igual
        ex = r.json()["externa"]
        self.assertIn("¿Está conectado", ex["error"])
        self.assertIsNotNone(ex["error_desde"])
        self.assertEqual(respaldo.problemas(), [])              # todavía no: puede ser un rato
        # Un día fallando: ya es un problema que se avisa
        config = respaldo.leer_externa()
        config["error_desde"] = (datetime.now() - timedelta(hours=25)).isoformat(timespec="seconds")
        respaldo.guardar_externa(config)
        self.assertTrue(any("falla desde" in p for p in respaldo.problemas()))
        # Vuelve el USB: el reintento de cada hora copia la última y limpia el error
        destino.mkdir()
        self.assertIsNotNone(respaldo.externa_si_toca())
        self.assertIsNone(respaldo.leer_externa()["ultimo_error"])
        self.assertIsNone(respaldo.externa_si_toca())           # ya está: no la copia otra vez
        self.assertEqual(respaldo.problemas(), [])

    def test_conserva_las_ultimas(self):
        destino = self.usb / "Copias"
        with mock.patch.object(respaldo, "CONSERVAR", 2):
            self.configurar(destino)
            for _ in range(3):
                self.admin.post("/respaldos")
        self.assertEqual(len(respaldo.copias(destino)), 2)

    def test_quitar(self):
        self.configurar(self.usb / "Copias")
        r = self.configurar("")
        self.assertEqual(r["externa"]["carpeta"], "")
        self.assertIn("Quitó la copia fuera del equipo", self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_aviso_por_correo_una_vez_por_dia(self):
        correo.guardar({"activo": True, "usuario": "a@b.c", "clave": "x", "destinatarios": ["d@e.f"]})
        self.addCleanup(correo.guardar, {})
        self.configurar(self.usb / "Copias")
        respaldo.guardar_externa({**respaldo.leer_externa(), "ultimo_error": "No se encuentra E:\\",
                                  "error_desde": (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")})
        with mock.patch.object(main.correo, "enviar") as enviar:
            main.avisar_problemas_copias()
            main.avisar_problemas_copias()
        self.assertEqual(enviar.call_count, 1)
        asunto, texto, html = enviar.call_args.args
        self.assertIn("copias de seguridad", asunto)
        self.assertIn("No se encuentra E:", texto)

    def test_poco_espacio(self):
        with mock.patch.object(respaldo, "espacio_libre", return_value=200 * 1024 ** 2):
            self.assertIn("poco espacio", respaldo.problemas()[0])
            r = self.admin.get("/respaldos").json()
            self.assertTrue(r["poco_espacio"])
            filas = dict(f[:2] for _, sec in main.datos_reporte_estado(self.db, 7)["secciones"] for f in sec)
            self.assertEqual(filas["Espacio libre en el disco"], "0.2 GB")
