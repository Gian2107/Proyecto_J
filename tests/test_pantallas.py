"""Pantallas: los scripts de cada página cargan en orden sin errores (herramientas/revisar_carga.mjs, con Node),
y ninguna página trae código escrito dentro del HTML (la política de seguridad no lo dejaría ejecutar).

La pantalla de Inventario está repartida en varios archivos que comparten variables y funciones. Si un
archivo usa, al cargarse, algo que está en uno posterior, la pantalla se rompe: esta prueba lo detecta."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from base import PROYECTO

NODE = shutil.which("node")
REVISAR = PROYECTO / "herramientas" / "revisar_carga.mjs"


def revisar(raiz: Path, pantalla: str = "index.html") -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(REVISAR), str(raiz), pantalla], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)


@unittest.skipUnless(NODE, "Node no está instalado")
class TestCargaDeInventario(unittest.TestCase):
    def test_inventario_carga_en_orden(self):
        r = revisar(PROYECTO)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("inventario/inicio.js", r.stdout)

    def test_la_revision_detecta_un_orden_malo(self):
        """La revisión sirve: si el primer archivo usa al cargarse una función del segundo, falla."""
        with tempfile.TemporaryDirectory() as carpeta:
            raiz = Path(carpeta)
            (raiz / "static" / "recursos").mkdir(parents=True)
            (raiz / "static" / "recursos" / "a.js").write_text("usar();\n", encoding="utf-8")
            (raiz / "static" / "recursos" / "b.js").write_text("function usar() {}\n", encoding="utf-8")
            (raiz / "static" / "index.html").write_text(
                '<script src="/recursos/a.js"></script>\n<script src="/recursos/b.js"></script>\n', encoding="utf-8")
            r = revisar(raiz)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ReferenceError", r.stdout)

    def test_todas_las_paginas_cargan_en_orden(self):
        for pagina in sorted(p.name for p in (PROYECTO / "static").glob("*.html")):
            with self.subTest(pagina=pagina):
                r = revisar(PROYECTO, pagina)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestSinCodigoDentroDelHTML(unittest.TestCase):
    """La política de seguridad solo deja ejecutar archivos .js de la app (script-src 'self'): un <script> con
    código adentro, un onclick="…" o un enlace javascript: no funcionarían. Esta prueba avisa antes."""

    def test_ni_scripts_ni_onclick(self):
        static = PROYECTO / "static"
        malos = []
        for archivo in [*static.rglob("*.html"), *static.rglob("*.js")]:
            texto = archivo.read_text(encoding="utf-8")
            nombre = archivo.relative_to(static).as_posix()
            if archivo.suffix == ".html" and re.search(r"<script(?![^>]*\ssrc=)[^>]*>", texto):
                malos.append(f"{nombre}: <script> con código adentro")
            for m in re.finditer(r"\son(click|change|input|submit|load|error|keydown|keyup|focus|blur)\s*=\s*[\"']", texto):
                malos.append(f"{nombre}: on{m.group(1)}=")
            if re.search(r"[\"']javascript:", texto):
                malos.append(f"{nombre}: enlace javascript:")
        self.assertEqual(malos, [])
