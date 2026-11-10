"""Actualización de bases antiguas y operaciones simultáneas.

Estas pruebas arrancan la app en procesos aparte, cada uno con su propia base,
igual que si fueran servidores distintos.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

from base import PROYECTO

PREPARAR = """
import os, sys
sys.path.insert(0, {proyecto!r})
import seguridad; seguridad.ITERACIONES = 1000
"""


def correr(codigo, bd, carpeta, espera=True):
    """Ejecuta código Python en un proceso nuevo, con la app apuntando a la base indicada."""
    entorno = dict(os.environ, INVENTARIO_DB=bd, INVENTARIO_RESPALDOS=os.path.join(carpeta, "respaldos"))
    script = PREPARAR.format(proyecto=str(PROYECTO)) + textwrap.dedent(codigo)
    proceso = subprocess.Popen([sys.executable, "-c", script], env=entorno,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if not espera:
        return proceso
    salida, error = proceso.communicate(timeout=120)
    if proceso.returncode != 0:
        raise AssertionError(error)
    return salida


class TestMigracion(unittest.TestCase):
    def test_base_antigua_se_actualiza_sin_perder_datos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            bd = os.path.join(carpeta, "antigua.db")
            con = sqlite3.connect(bd)
            # Esquema de la primera versión de la app
            con.executescript("""
                CREATE TABLE productos (id INTEGER PRIMARY KEY, codigo VARCHAR(50) UNIQUE, nombre VARCHAR(200),
                    tipo VARCHAR(30), unidad VARCHAR(20), stock_minimo FLOAT);
                CREATE TABLE movimientos (id INTEGER PRIMARY KEY, producto_id INTEGER, cantidad FLOAT,
                    motivo VARCHAR(100), usuario VARCHAR(100), fecha DATETIME);
                INSERT INTO productos VALUES (1, 'A', 'Harina', 'insumo', 'kg', 5);
                INSERT INTO movimientos VALUES (1, 1, 12, 'compra', 'Admin', '2026-11-01 10:00:00');
                INSERT INTO movimientos VALUES (2, 1, -4, 'venta', 'Admin', '2026-11-02 10:00:00');
            """)
            con.commit()
            con.close()

            salida = correr("""
                import main
                from database import SessionLocal
                print(main.calcular_stock(SessionLocal(), 1))
            """, bd, carpeta)
            self.assertEqual(float(salida.strip().splitlines()[-1]), 8)

            con = sqlite3.connect(bd)
            cols = {f[1] for f in con.execute("PRAGMA table_info(movimientos)")}
            self.assertTrue({"anulado", "usuario_id", "anulado_motivo"} <= cols)
            self.assertIn("activo", {f[1] for f in con.execute("PRAGMA table_info(productos)")})
            self.assertEqual(con.execute("SELECT activo FROM productos").fetchone()[0], 1)
            con.close()
            # Antes de modificarla se guardó una copia
            self.assertEqual(len(os.listdir(os.path.join(carpeta, "respaldos"))), 1)


class TestSalidasSimultaneas(unittest.TestCase):
    def test_dos_servidores_no_dejan_stock_negativo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            bd = os.path.join(carpeta, "carrera.db")
            correr("""
                from fastapi.testclient import TestClient
                import main, seguridad
                from database import SessionLocal
                from models import Usuario
                db = SessionLocal()
                db.add(Usuario(username="adm", nombre="Admin", clave_hash=seguridad.hashear_clave("clave1234"), rol="admin"))
                db.commit()
                c = TestClient(main.app)
                c.post("/login", json={"username": "adm", "clave": "clave1234"})
                c.post("/productos", json={"codigo": "A", "nombre": "Harina"})
                c.post("/productos/1/movimientos", json={"cantidad": 10, "motivo": "compra"})
            """, bd, carpeta)

            # Dos procesos intentan 10 salidas de 1 cada uno, con solo 10 en stock
            senal = os.path.join(carpeta, "largar")
            servidor = f"""
                import time
                from fastapi.testclient import TestClient
                import main
                c = TestClient(main.app)
                c.post("/login", json={{"username": "adm", "clave": "clave1234"}})
                while not os.path.exists({senal!r}): time.sleep(.001)
                print(sum(c.post("/productos/1/movimientos", json={{"cantidad": -1, "motivo": "venta"}}).status_code == 200
                          for _ in range(10)))
            """
            procesos = [correr(servidor, bd, carpeta, espera=False) for _ in range(2)]
            time.sleep(5)
            open(senal, "w").close()
            aceptadas = 0
            for p in procesos:
                salida, error = p.communicate(timeout=120)
                self.assertEqual(p.returncode, 0, error)
                aceptadas += int(salida.strip().splitlines()[-1])

            con = sqlite3.connect(bd)
            stock = con.execute("SELECT SUM(cantidad) FROM movimientos WHERE anulado = 0").fetchone()[0]
            con.close()
            self.assertEqual(aceptadas, 10)
            self.assertEqual(stock, 0)
