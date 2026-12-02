"""Corregir un movimiento (cantidad, guía, cliente, precio) sin anularlo, con registro de quién y qué cambió."""
from datetime import datetime, timedelta

from base import PruebaBase
from models import Movimiento


class TestCorregir(PruebaBase):
    def setUp(self):
        super().setUp()
        self.prod = self.crear_producto(minimo=5)
        self.mover(self.prod, 20)                                  # compra del admin
        self.compra = self.ultimo_id()
        self.mover(self.prod, -8, "venta", cliente=self.op)        # venta del operario
        self.venta = self.ultimo_id()

    def ultimo_id(self):
        return self.movimientos()[0]["id"]

    def corregir(self, quien, mov, estado=200, motivo="Se anotó mal", **cambios):
        r = quien.put(f"/movimientos/{mov}", json={"motivo": motivo, **cambios})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def mov(self, mov_id):
        return next(m for m in self.movimientos() if m["id"] == mov_id)

    def test_corrige_la_cantidad_y_recalcula_el_stock(self):
        self.corregir(self.admin, self.compra, cantidad=25)
        self.assertEqual(self.stock(self.prod), 17)                  # 25 − 8
        self.assertEqual(self.mov(self.compra)["cantidad"], 25)
        self.corregir(self.op, self.venta, cantidad=5)               # la salida sigue siendo salida
        self.assertEqual(self.mov(self.venta)["cantidad"], -5)
        self.assertEqual(self.stock(self.prod), 20)
        m = self.mov(self.venta)
        self.assertEqual(m["corregido_por"], "Operario")
        self.assertIsNotNone(m["corregido_fecha"])

    def test_queda_en_el_registro_de_cambios(self):
        self.corregir(self.admin, self.venta, cantidad=6, documento="F001-123", cliente="Bodega Rosa",
                      motivo="Eran 6 cajas")
        texto = self.admin.get("/registro").json()["registro"][0]["descripcion"]
        for parte in ("Corrigió", "cantidad 8 → 6 kg", "guía o factura vacío → F001-123",
                      "cliente vacío → Bodega Rosa", "Motivo: Eran 6 cajas", "registrado por Operario"):
            self.assertIn(parte, texto)

    def test_no_deja_el_stock_en_negativo(self):
        r = self.corregir(self.admin, self.compra, 400, cantidad=5)  # ya salieron 8: quedaría en −3
        self.assertIn("quedaría en -3", r["detail"])
        self.corregir(self.admin, self.venta, 400, cantidad=30)      # salir 30 cuando hay 20
        self.assertEqual(self.stock(self.prod), 12)

    def test_permisos_como_para_anular(self):
        self.corregir(self.op, self.compra, 403, cantidad=21)        # no es suyo
        m = self.db.get(Movimiento, self.venta)
        m.fecha = datetime.now() - timedelta(minutes=45)
        self.db.commit()
        self.corregir(self.op, self.venta, 403, cantidad=7)          # ya pasaron los 30 minutos
        self.corregir(self.admin, self.venta, cantidad=7)            # el admin sí
        self.assertFalse(next(m for m in self.movimientos(self.op) if m["id"] == self.compra)["puede_corregir"])

    def test_precio_solo_en_ventas_y_solo_el_admin(self):
        self.corregir(self.op, self.venta, 403, precio_unitario=12.5)
        self.corregir(self.admin, self.compra, 400, precio_unitario=12.5)
        self.corregir(self.admin, self.venta, precio_unitario=12.5)
        self.assertEqual(self.mov(self.venta)["precio_unitario"], 12.5)

    def test_reglas(self):
        self.corregir(self.admin, self.venta, 400, motivo=" ", cantidad=7)          # sin motivo
        self.corregir(self.admin, self.venta, 400, cantidad=8)                      # no cambia nada
        self.corregir(self.admin, self.venta, 422, cantidad=0)                      # cantidad cero
        self.corregir(self.admin, 99999, 404, cantidad=1)
        self.admin.post(f"/movimientos/{self.venta}/anular", json={"motivo": "Duplicado"})
        self.corregir(self.admin, self.venta, 400, cantidad=7)                      # anulado

    def test_lo_unido_a_otros_solo_cambia_guia_y_cliente(self):
        """Una producción (o traslado, devolución) va unida a otros movimientos: su cantidad no se toca."""
        self.db.add(Movimiento(producto_id=self.prod, cantidad=-1, motivo="consumo en producción: x",
                               usuario="Admin", origen_id=self.compra))
        self.db.commit()
        r = self.corregir(self.admin, self.compra, 400, cantidad=30)
        self.assertIn("anúlalo y regístralo de nuevo", r["detail"])
        self.corregir(self.admin, self.compra, documento="G-55")
        consumo = self.movimientos()[0]
        self.corregir(self.admin, consumo["id"], 400, documento="X")               # el consumo mismo, tampoco
        self.assertFalse(self.mov(self.compra)["corregir_cantidad"])
        self.assertTrue(self.mov(self.venta)["corregir_cantidad"])

    def test_aviso_de_stock_bajo(self):
        self.corregir(self.admin, self.venta, cantidad=17)            # quedan 3, bajo el mínimo de 5
        self.assertEqual(self.producto(self.prod)["estado"], "bajo")
