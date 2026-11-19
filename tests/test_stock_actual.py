"""El stock ya calculado (tabla stock_actual) siempre coincide con sumar los movimientos."""
from sqlalchemy import text

from base import PruebaBase
from database import engine, preparar_stock


class TestStockActual(PruebaBase):
    def comparar(self):
        """La tabla, comparada con la suma directa de los movimientos vigentes."""
        with engine.connect() as con:
            guardado = {(p, a): round(s, 6) for p, a, s in con.execute(text(
                "SELECT producto_id, almacen_id, stock FROM stock_actual")) if abs(s) > 1e-9}
            sumado = {(p, a): round(s, 6) for p, a, s in con.execute(text(
                "SELECT producto_id, COALESCE(almacen_id, 0), SUM(cantidad) FROM movimientos WHERE anulado = 0 "
                "GROUP BY 1, 2")) if abs(s) > 1e-9}
            ultimo_guardado = dict(con.execute(text("SELECT producto_id, MAX(ultimo) FROM stock_actual GROUP BY 1")).all())
            ultimo_sumado = dict(con.execute(text(
                "SELECT producto_id, MAX(fecha) FROM movimientos WHERE anulado = 0 GROUP BY 1")).all())
        self.assertEqual(guardado, sumado)
        for pid, fecha in ultimo_sumado.items():
            self.assertEqual(ultimo_guardado.get(pid), fecha)

    def mov(self, pid, cantidad, motivo="compra", **extra):
        r = self.admin.post(f"/productos/{pid}/movimientos", json={"cantidad": cantidad, "motivo": motivo, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_coincide_despues_de_todo_tipo_de_operaciones(self):
        harina = self.crear_producto()
        pan = self.crear_producto(codigo="PT-1", nombre="Pan", unidad="unidad", tipo="terminado")
        mp = self.admin.post("/almacenes", json={"nombre": "Materia prima"}).json()["id"]
        self.admin.put(f"/productos/{pan}/receta", json={"rinde": 10, "insumos": [{"insumo_id": harina, "cantidad": 2.5}]})
        self.mov(harina, 100.3)
        self.mov(harina, 40, almacen_id=mp)
        self.mov(harina, -12.7, "venta")
        self.comparar()
        self.mov(pan, 20, "producción terminada")                                  # descuenta 5 de harina
        self.assertAlmostEqual(self.stock(harina), 140.3 - 12.7 - 5)
        self.admin.post(f"/productos/{harina}/traslados", json={"cantidad": 30, "desde_id": mp,
                                                                "hacia_id": self.admin.get("/almacenes").json()[0]["id"]})
        self.comparar()
        # Anular la producción devuelve los insumos
        prod = next(m for m in self.movimientos() if m["motivo"] == "producción terminada")
        self.assertEqual(self.admin.post(f"/movimientos/{prod['id']}/anular", json={"motivo": "prueba"}).status_code, 200)
        self.comparar()
        # Conteo físico
        self.admin.post("/conteo", json={"lineas": [{"producto_id": harina, "esperado": self.stock(harina) - 10,
                                                     "contado": 90}], "almacen_id": None})
        self.comparar()
        # Borrar movimientos a mano (por ejemplo, al restaurar) también se refleja
        with engine.begin() as con:
            con.execute(text("DELETE FROM movimientos WHERE motivo = 'venta'"))
        self.comparar()
        self.assertEqual(self.stock(harina), self.producto(harina)["stock"])

    def test_se_recalcula_al_arrancar(self):
        harina = self.crear_producto()
        self.mov(harina, 50)
        with engine.begin() as con:                                                # una diferencia cualquiera
            con.execute(text("UPDATE stock_actual SET stock = 999"))
        self.assertEqual(self.stock(harina), 999)
        preparar_stock()
        self.assertEqual(self.stock(harina), 50)
        self.comparar()

    def test_una_copia_vieja_sin_tabla_se_completa(self):
        harina = self.crear_producto()
        self.mov(harina, 7)
        with engine.begin() as con:                                                # como una base de antes
            for nombre in ("stock_al_insertar", "stock_al_cambiar", "stock_al_borrar"):
                con.execute(text(f"DROP TRIGGER {nombre}"))
            con.execute(text("DELETE FROM stock_actual"))
        preparar_stock()
        self.assertEqual(self.stock(harina), 7)
        self.mov(harina, 3)
        self.assertEqual(self.stock(harina), 10)
