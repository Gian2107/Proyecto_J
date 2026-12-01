"""Migraciones numeradas y redondeo de dinero."""
import unittest

from sqlalchemy import text

from base import PruebaBase, engine
import database
import numeros


class TestRedondeo(unittest.TestCase):
    def test_dinero_como_un_contador(self):
        # round() de Python daría 0.12, 2.67 y 1.0: la mitad debe subir
        self.assertEqual(numeros.dinero(0.125), 0.13)
        self.assertEqual(numeros.dinero(2.675), 2.68)
        self.assertEqual(numeros.dinero(1.005), 1.01)
        self.assertEqual(numeros.dinero(-2.675), -2.68)
        self.assertEqual(numeros.dinero(0.1 + 0.2), 0.3)
        self.assertEqual(numeros.dinero(None), 0)

    def test_costo_y_cantidad(self):
        self.assertEqual(numeros.costo(0.00045), 0.0005)
        self.assertEqual(numeros.cantidad(0.30000000000000004), 0.3)


class TestMigraciones(PruebaBase):
    def test_la_base_de_las_pruebas_esta_al_dia(self):
        self.assertEqual(database.version_esquema(), database.ULTIMA_MIGRACION)
        self.assertEqual(database.migraciones_pendientes(), [])

    def test_una_base_vieja_se_migra_una_sola_vez(self):
        p = self.crear_producto()
        with engine.begin() as con:
            con.execute(text("UPDATE productos SET costo = 0.30000000000000004 WHERE id = :p"), {"p": p})
            con.execute(text("INSERT INTO movimientos (producto_id, cantidad, motivo, usuario, fecha, anulado, tipo, "
                             "documento, cliente) VALUES (:p, 0.1 + 0.2, 'compra', 'x', CURRENT_TIMESTAMP, 0, 'compra', '', '')"),
                        {"p": p})
            con.execute(text("PRAGMA user_version = 0"))                      # como una base de antes
        self.assertEqual([n for n, _d in database.migraciones_pendientes()], [1])
        self.assertEqual(database.migrar(), [1])
        self.assertEqual(database.migrar(), [])                               # la segunda vez no hace nada
        self.assertEqual(database.version_esquema(), database.ULTIMA_MIGRACION)
        with engine.connect() as con:
            costo = con.execute(text("SELECT costo FROM productos WHERE id = :p"), {"p": p}).scalar()
            cantidad = con.execute(text("SELECT cantidad FROM movimientos WHERE producto_id = :p"), {"p": p}).scalar()
        self.assertEqual((costo, cantidad), (0.3, 0.3))

    def test_si_falla_no_queda_a_medias(self):
        def rompe(con):
            con.exec_driver_sql("UPDATE productos SET costo = 99")
            raise RuntimeError("falla a propósito")
        p = self.crear_producto()
        originales = database.MIGRACIONES
        database.MIGRACIONES = originales + ((database.ULTIMA_MIGRACION + 1, "rota", rompe),)
        try:
            with self.assertRaises(RuntimeError):
                database.migrar()
        finally:
            database.MIGRACIONES = originales
        self.assertEqual(database.version_esquema(), database.ULTIMA_MIGRACION)
        self.assertEqual(self.producto(p)["costo"], 0)                       # el UPDATE se deshizo
