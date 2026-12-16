"""Productos, entradas y salidas, anulaciones e historial."""
import json
from datetime import datetime, timedelta

from base import PruebaBase, SessionLocal
from models import Movimiento


class TestProductos(PruebaBase):
    def test_crear_normaliza_codigo(self):
        prod = self.crear_producto(codigo=" ins-010 ", nombre=" Sal ")
        p = self.producto(prod)
        self.assertEqual((p["codigo"], p["nombre"], p["stock"], p["activo"]), ("INS-010", "Sal", 0, True))

    def test_crear_validaciones(self):
        self.crear_producto(codigo="A")
        casos = {
            "código repetido": ({"codigo": "a", "nombre": "X"}, 400),
            "sin nombre": ({"codigo": "B", "nombre": "  "}, 400),
            "tipo inválido": ({"codigo": "B", "nombre": "X", "tipo": "otro"}, 400),
            "mínimo negativo": ({"codigo": "B", "nombre": "X", "stock_minimo": -1}, 400),
            "mínimo enorme": ({"codigo": "B", "nombre": "X", "stock_minimo": 5e9}, 422),
            "código largo": ({"codigo": "B" * 60, "nombre": "X"}, 422),
        }
        for nombre, (datos, estado) in casos.items():
            with self.subTest(nombre):
                self.assertEqual(self.admin.post("/productos", json=datos).status_code, estado)

    def test_editar(self):
        a, b = self.crear_producto(codigo="A"), self.crear_producto(codigo="B", nombre="Azucar")
        self.mover(a, 8)
        r = self.admin.put(f"/productos/{a}", json={"codigo": "A", "nombre": "Harina fina", "tipo": "insumo",
                                                    "unidad": "kg", "stock_minimo": 10})
        self.assertEqual(r.status_code, 200)
        p = self.producto(a)
        self.assertEqual((p["nombre"], p["stock"], p["estado"]), ("Harina fina", 8, "bajo"))
        r = self.admin.put(f"/productos/{a}", json={"codigo": "b", "nombre": "X", "tipo": "insumo"})
        self.assertIn("ya lo usa Azucar", r.json()["detail"])

    def test_desactivar_solo_sin_stock(self):
        prod = self.crear_producto()
        self.mover(prod, 3)
        r = self.admin.post(f"/productos/{prod}/activo", json={"activo": False})
        self.assertEqual(r.status_code, 400)
        self.mover(prod, -3, "ajuste")
        self.assertEqual(self.admin.post(f"/productos/{prod}/activo", json={"activo": False}).status_code, 200)
        # Desactivado: sin movimientos y fuera de los reportes
        self.mover(prod, 1, estado=400)
        self.assertEqual(self.admin.get("/reportes/stock-bajo").json()["productos"], [])
        self.assertEqual(self.admin.post(f"/productos/{prod}/activo", json={"activo": True}).status_code, 200)
        self.mover(prod, 1)


class TestMovimientos(PruebaBase):
    def setUp(self):
        super().setUp()
        self.prod = self.crear_producto()

    def test_entradas_y_salidas(self):
        self.mover(self.prod, 10)
        r = self.mover(self.prod, -4, "venta")
        self.assertEqual((r["stock_anterior"], r["stock_actual"]), (10, 6))
        self.assertEqual(self.stock(self.prod), 6)

    def test_no_deja_stock_negativo(self):
        self.mover(self.prod, 2)
        r = self.mover(self.prod, -3, "venta", estado=400)
        self.assertIn("Stock insuficiente", r["detail"])
        self.assertEqual(self.stock(self.prod), 2)

    def test_estado_del_stock(self):
        self.assertEqual(self.producto(self.prod)["estado"], "nuevo")      # recién creado: todavía no es alarma
        self.mover(self.prod, 5)
        self.assertEqual(self.producto(self.prod)["estado"], "bajo")   # mínimo 5
        self.mover(self.prod, 1)
        self.assertEqual(self.producto(self.prod)["estado"], "ok")

    def test_validaciones(self):
        casos = {
            "cero": ('{"cantidad": 0, "motivo": "compra"}', 400),
            "infinito": ('{"cantidad": Infinity, "motivo": "compra"}', 422),
            "NaN": ('{"cantidad": NaN, "motivo": "compra"}', 422),
            "enorme": ('{"cantidad": 1e12, "motivo": "compra"}', 422),
            "texto": ('{"cantidad": "mucho", "motivo": "compra"}', 422),
            "motivo vacío": ('{"cantidad": 1, "motivo": "  "}', 400),
            "motivo largo": (json.dumps({"cantidad": 1, "motivo": "x" * 150}), 422),
        }
        for nombre, (cuerpo, estado) in casos.items():
            with self.subTest(nombre):
                r = self.admin.post(f"/productos/{self.prod}/movimientos", content=cuerpo,
                                    headers={"Content-Type": "application/json"})
                self.assertEqual(r.status_code, estado)
                self.assertIsInstance(r.json()["detail"], str)   # mensaje legible, no detalle técnico
        self.assertEqual(self.stock(self.prod), 0)


class TestAnular(PruebaBase):
    def setUp(self):
        super().setUp()
        self.prod = self.crear_producto()
        self.mover(self.prod, 20)                                  # movimiento del admin
        self.salida = self.ultimo_id()
        self.mover(self.prod, -8, "venta", cliente=self.op)        # movimiento del operario
        self.salida_op = self.ultimo_id()

    def ultimo_id(self):
        return self.movimientos()[0]["id"]

    def anular(self, cliente, mov, motivo="Cantidad equivocada"):
        return cliente.post(f"/movimientos/{mov}/anular", json={"motivo": motivo})

    def test_operario_anula_lo_suyo_reciente(self):
        self.assertEqual(self.anular(self.op, self.salida_op).status_code, 200)
        self.assertEqual(self.stock(self.prod), 20)
        m = next(m for m in self.movimientos() if m["id"] == self.salida_op)
        self.assertTrue(m["anulado"])
        self.assertEqual(m["anulado_por"], "Operario")

    def test_operario_no_anula_lo_ajeno_ni_lo_viejo(self):
        self.assertEqual(self.anular(self.op, self.salida).status_code, 403)
        m = self.db.get(Movimiento, self.salida_op)
        m.fecha = datetime.now() - timedelta(minutes=45)
        self.db.commit()
        self.assertEqual(self.anular(self.op, self.salida_op).status_code, 403)
        self.assertEqual(self.anular(self.admin, self.salida_op).status_code, 200)

    def test_reglas(self):
        self.assertEqual(self.anular(self.admin, self.salida_op, " ").status_code, 400)       # sin motivo
        self.assertEqual(self.anular(self.admin, self.salida_op).status_code, 200)
        self.assertEqual(self.anular(self.admin, self.salida_op).status_code, 400)           # dos veces
        self.mover(self.prod, -15, "venta")                                                   # quedan 5
        r = self.anular(self.admin, self.salida)                                              # entrada ya usada
        self.assertEqual(r.status_code, 400)
        self.assertIn("quedaría en -15", r.json()["detail"])

    def test_anulados_no_cuentan(self):
        self.anular(self.admin, self.salida_op)
        detalle = self.admin.get(f"/productos/{self.prod}/detalle").json()
        self.assertEqual(len(detalle["ultimos"]), 1)
        hoy = self.admin.get("/reportes/resumen?dias=1").json()["hoy"]
        self.assertEqual(hoy, {"entradas": 1, "salidas": 0})


class TestHistorialPorFechas(PruebaBase):
    def test_filtra_por_dias_completos(self):
        prod = self.crear_producto()
        hoy = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
        for dias in (0, 0, 1, 5, 10, 40):
            self.db.add(Movimiento(producto_id=prod, cantidad=1, motivo="compra", usuario="Admin",
                                   fecha=hoy - timedelta(days=dias)))
        self.db.add(Movimiento(producto_id=prod, cantidad=1, motivo="compra", usuario="Admin",
                               fecha=hoy.replace(hour=23, minute=59)))
        self.db.commit()
        dia = lambda n: (hoy - timedelta(days=n)).date().isoformat()
        self.assertEqual(len(self.movimientos()), 7)
        self.assertEqual(len(self.movimientos(desde=dia(0), hasta=dia(0))), 3)   # incluye las 23:59
        self.assertEqual(len(self.movimientos(desde=dia(6), hasta=dia(0))), 5)
        self.assertEqual(len(self.movimientos(hasta=dia(10))), 2)
        r = self.admin.get("/movimientos", params={"desde": dia(0), "hasta": dia(5)})
        self.assertEqual(r.status_code, 400)
        r = self.admin.get("/movimientos", params={"limite": 3}).json()
        self.assertEqual((len(r["movimientos"]), r["truncado"]), (3, True))


class TestTerminadoNoSeConsume(PruebaBase):
    def test_un_terminado_no_sale_como_consumo_en_produccion(self):
        pt = self.crear_producto(codigo="PT-1", nombre="Lavavajilla", tipo="terminado")
        self.mover(pt, 10, "producción terminada")
        r = self.mover(pt, -2, "consumo en producción", estado=400)
        self.assertIn("no se consume en producción", r["detail"])
        self.mover(pt, -2, "venta")                                  # vender o dar de baja, sí
        self.mover(pt, -1, "merma: roto")
        insumo = self.crear_producto(codigo="INS-1", nombre="Soda")
        self.mover(insumo, 5)
        self.mover(insumo, -1, "consumo en producción")              # un insumo, sí

