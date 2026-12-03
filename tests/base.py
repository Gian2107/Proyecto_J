"""Base común de las pruebas.

Cada ejecución usa una base de datos temporal propia: nunca se toca inventario.db.
Las variables de entorno se fijan ANTES de importar la app, porque database.py
lee INVENTARIO_DB al importarse.
"""
import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PROYECTO = Path(__file__).resolve().parent.parent
CARPETA = tempfile.mkdtemp(prefix="inventario_pruebas_")
os.environ["INVENTARIO_DB"] = os.path.join(CARPETA, "prueba.db")
os.environ["INVENTARIO_RESPALDOS"] = os.path.join(CARPETA, "respaldos")
os.environ["INVENTARIO_CORREO"] = os.path.join(CARPETA, "correo.json")
sys.path.insert(0, str(PROYECTO))
atexit.register(shutil.rmtree, CARPETA, ignore_errors=True)

import seguridad  # noqa: E402

# Menos iteraciones del cifrado para que las pruebas sean rápidas (solo en pruebas)
seguridad.ITERACIONES = 1000

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from database import Base, SessionLocal, engine  # noqa: E402
from models import Usuario  # noqa: E402

CLAVE = "clave1234"


class PruebaBase(unittest.TestCase):
    """Deja la base vacía con un administrador (adm) y un operario (op) con sesión iniciada."""

    def setUp(self):
        with engine.begin() as con:
            for tabla in reversed(Base.metadata.sorted_tables):
                con.execute(tabla.delete())
        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        self.crear_usuario("adm", "Admin", "admin")
        self.crear_usuario("op", "Operario", "operario")
        self.admin = self.entrar("adm")
        self.op = self.entrar("op")

    # ---------- Ayudas ----------
    def crear_usuario(self, username, nombre, rol):
        self.db.add(Usuario(username=username, nombre=nombre,
                            clave_hash=seguridad.hashear_clave(CLAVE), rol=rol))
        self.db.commit()

    def entrar(self, username, clave=CLAVE):
        cliente = TestClient(main.app)
        r = cliente.post("/login", json={"username": username, "clave": clave})
        self.assertEqual(r.status_code, 200, r.text)
        return cliente

    def crear_producto(self, codigo="INS-001", nombre="Harina", unidad="kg", minimo=5, tipo="insumo"):
        r = self.admin.post("/productos", json={"codigo": codigo, "nombre": nombre, "unidad": unidad,
                                                "stock_minimo": minimo, "tipo": tipo})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def mover(self, producto_id, cantidad, motivo="compra", cliente=None, estado=200):
        r = (cliente or self.admin).post(f"/productos/{producto_id}/movimientos",
                                         json={"cantidad": cantidad, "motivo": motivo})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def producto(self, producto_id):
        return next(p for p in self.admin.get("/productos").json() if p["id"] == producto_id)

    def stock(self, producto_id):
        return self.producto(producto_id)["stock"]

    def movimientos(self, cliente=None, **filtros):
        return (cliente or self.admin).get("/movimientos", params=filtros).json()["movimientos"]


def pagina_con_scripts(cliente, ruta: str) -> str:
    """El HTML de una página junto con el de sus scripts propios (el código de cada página va en su .js)."""
    import re
    html = cliente.get(ruta).text
    return html + "".join(cliente.get(src).text for src in re.findall(r'<script src="(/recursos/[^"]+)"', html))
