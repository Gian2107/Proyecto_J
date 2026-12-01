"""Tipo fijo de cada movimiento: la clasificación de Python y la de SQL dan lo mismo, y los movimientos
que ya estaban en la base se completan solos."""
from sqlalchemy import text

from base import PruebaBase, SessionLocal, engine
from database import preparar_stock
import tipos

MOTIVOS = {
    "compra": "compra", "Venta": "venta", "producción terminada": "produccion",
    "consumo en producción: 100 Lavavajilla": "consumo", "devolución": "devolucion",
    "devolución con fallas (para reproceso)": "fallas", "reprocesado en producción: 5 Lavavajilla": "reproceso",
    "ajuste por conteo físico: fin de mes": "conteo", "merma: vencido": "merma", "merma": "merma",
    "ajuste": "ajuste", "inventario inicial": "inicial", "traslado a Planta": "traslado",
    "traslado desde Almacén principal": "traslado", "algo raro": "otro", "": "otro",
}


class TestClasificacion(PruebaBase):
    def test_python_y_sql_dan_lo_mismo(self):
        with engine.connect() as con:
            for motivo, esperado in MOTIVOS.items():
                with self.subTest(motivo=motivo):
                    self.assertEqual(tipos.tipo_de_motivo(motivo), esperado)
                    sql = con.execute(text(f"SELECT {tipos.caso_sql(':m')}"), {"m": motivo}).scalar()
                    self.assertEqual(sql, esperado)

    def test_un_movimiento_nuevo_sale_con_su_tipo(self):
        p = self.crear_producto()
        self.mover(p, 5)
        self.mover(p, -1, "merma: vencido")
        with SessionLocal() as db:
            vistos = [t for (t,) in db.execute(text("SELECT tipo FROM movimientos ORDER BY id"))]
        self.assertEqual(vistos, ["compra", "merma"])

    def test_los_movimientos_viejos_sin_tipo_se_completan(self):
        p = self.crear_producto()
        self.mover(p, 10)
        with engine.begin() as con:
            # Como una base de antes del campo: el trigger se quita para simularla
            con.execute(text("DROP TRIGGER IF EXISTS movimientos_tipo"))
            con.execute(text("INSERT INTO movimientos (producto_id, cantidad, motivo, usuario, fecha, anulado, tipo, "
                             "documento, cliente) VALUES (:p, -2, 'consumo en producción: 3 Pan', 'x', CURRENT_TIMESTAMP, 0, "
                             "'', '', '')"), {"p": p})
            con.execute(text("UPDATE movimientos SET tipo = ''"))
        preparar_stock()
        with SessionLocal() as db:
            vistos = sorted(t for (t,) in db.execute(text("SELECT tipo FROM movimientos")))
        self.assertEqual(vistos, ["compra", "consumo"])

    def test_insertar_por_sql_tambien_pone_el_tipo(self):
        p = self.crear_producto()
        with engine.begin() as con:
            con.execute(text("INSERT INTO movimientos (producto_id, cantidad, motivo, usuario, fecha, anulado, tipo, "
                             "documento, cliente) VALUES (:p, 3, 'inventario inicial', 'x', CURRENT_TIMESTAMP, 0, '', '', '')"),
                        {"p": p})
            tipo = con.execute(text("SELECT tipo FROM movimientos WHERE producto_id = :p"), {"p": p}).scalar()
        self.assertEqual(tipo, "inicial")
