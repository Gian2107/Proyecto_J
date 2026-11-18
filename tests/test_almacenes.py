"""Varios almacenes: stock por almacén, traslados, producción, lotes, conteo e importación."""
import base64

from base import PruebaBase
import excel


class TestAlmacenes(PruebaBase):
    def setUp(self):
        super().setUp()
        lista = self.admin.get("/almacenes").json()
        self.principal = lista[0]["id"]                       # se crea solo: «Almacén principal»
        self.mp = self.crear_almacen("Materia prima")
        self.pt = self.crear_almacen("Producto terminado")

    def crear_almacen(self, nombre, estado=200):
        r = self.admin.post("/almacenes", json={"nombre": nombre})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json().get("id")

    def mov(self, producto_id, cantidad, motivo="compra", almacen=None, estado=200, cliente=None, **extra):
        r = (cliente or self.admin).post(f"/productos/{producto_id}/movimientos",
                                         json={"cantidad": cantidad, "motivo": motivo, "almacen_id": almacen, **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def trasladar(self, producto_id, cantidad, desde, hacia, estado=200, **extra):
        r = self.op.post(f"/productos/{producto_id}/traslados",
                         json={"cantidad": cantidad, "desde_id": desde, "hacia_id": hacia, **extra})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def en(self, producto_id, almacen):
        return self.producto(producto_id)["stock_almacenes"].get(str(almacen), 0)

    def test_crear_y_validar_almacenes(self):
        nombres = [a["nombre"] for a in self.admin.get("/almacenes").json()]
        self.assertEqual(nombres, ["Almacén principal", "Materia prima", "Producto terminado"])
        self.crear_almacen("materia  PRIMA", estado=400)                 # repetido
        self.crear_almacen("x", estado=400)
        self.assertEqual(self.op.post("/almacenes", json={"nombre": "Tienda"}).status_code, 403)
        r = self.admin.put(f"/almacenes/{self.mp}", json={"nombre": "Insumos"})
        self.assertEqual(r.json()["nombre"], "Insumos")
        self.assertIn("Renombró el almacén Materia prima → Insumos", self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_stock_por_almacen_y_salidas(self):
        hipo = self.crear_producto(codigo="INS-1", nombre="Hipoclorito", minimo=10)
        self.mov(hipo, 100, almacen=self.mp)
        self.mov(hipo, 5)                                                  # sin almacén: va al principal
        p = self.producto(hipo)
        self.assertEqual((p["stock"], self.en(hipo, self.mp), self.en(hipo, self.principal)), (105, 100, 5))
        r = self.mov(hipo, -20, "venta", almacen=self.pt, estado=400)
        self.assertIn("Stock insuficiente en Producto terminado", r["detail"])
        self.mov(hipo, -20, "consumo en producción", almacen=self.mp)
        self.assertEqual(self.en(hipo, self.mp), 80)
        self.assertEqual(self.movimientos()[0]["almacen"], "Materia prima")
        ficha = {a["nombre"]: a["stock"] for a in self.admin.get(f"/productos/{hipo}/detalle").json()["almacenes"]}
        self.assertEqual(ficha, {"Almacén principal": 5, "Materia prima": 80, "Producto terminado": 0})

    def test_traslados(self):
        lejia = self.crear_producto(codigo="PT-1", nombre="Lejía", unidad="unidad", tipo="terminado")
        self.mov(lejia, 50, "producción terminada", almacen=self.mp)
        self.trasladar(lejia, 60, self.mp, self.pt, estado=400)
        self.trasladar(lejia, 10, self.mp, self.mp, estado=400)
        r = self.trasladar(lejia, 30, self.mp, self.pt)
        self.assertEqual((r["en_desde"], r["en_hacia"]), (20, 30))
        self.assertEqual(self.stock(lejia), 50)                            # el total no cambia
        # El traslado no cuenta como entrada ni salida en el resumen
        hoy = self.admin.get("/reportes/resumen").json()["hoy"]
        self.assertEqual((hoy["entradas"], hoy["salidas"]), (1, 0))
        # La entrada del traslado no se anula sola; la salida deshace todo
        movs = self.movimientos()
        entrada = next(m for m in movs if m["motivo"] == "traslado desde Materia prima")
        salida = next(m for m in movs if m["motivo"] == "traslado a Producto terminado")
        r = self.admin.post(f"/movimientos/{entrada['id']}/anular", json={"motivo": "prueba"})
        self.assertIn("parte de un traslado", r.json()["detail"])
        # Si en el destino ya se vendió, no se puede anular
        self.mov(lejia, -25, "venta", almacen=self.pt)
        r = self.admin.post(f"/movimientos/{salida['id']}/anular", json={"motivo": "prueba"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Producto terminado", r.json()["detail"])
        self.mov(lejia, 25, "ajuste", almacen=self.pt)
        r = self.admin.post(f"/movimientos/{salida['id']}/anular", json={"motivo": "me equivoqué de almacén"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((self.en(lejia, self.mp), self.en(lejia, self.pt)), (50, 0))

    def test_produccion_toma_insumos_de_otro_almacen(self):
        hipo = self.crear_producto(codigo="INS-1", nombre="Hipoclorito", unidad="kg")
        lejia = self.crear_producto(codigo="PT-1", nombre="Lejía", unidad="unidad", tipo="terminado")
        self.admin.put(f"/productos/{lejia}/receta", json={"rinde": 1, "insumos": [{"insumo_id": hipo, "cantidad": 0.5}]})
        self.mov(hipo, 40, almacen=self.mp)
        r = self.mov(lejia, 100, "producción terminada", almacen=self.pt, almacen_insumos_id=self.pt, estado=400)
        self.assertIn("No alcanzan los insumos en Producto terminado", r["detail"])
        self.mov(lejia, 60, "producción terminada", almacen=self.pt, almacen_insumos_id=self.mp)
        self.assertEqual((self.en(lejia, self.pt), self.en(hipo, self.mp)), (60, 10))
        receta = self.admin.get(f"/productos/{lejia}/receta", params={"almacen_id": self.mp}).json()
        self.assertEqual(receta["insumos"][0]["stock"], 10)

    def test_lotes_por_almacen(self):
        hipo = self.crear_producto(codigo="INS-1", nombre="Hipoclorito", unidad="kg")
        p = self.producto(hipo)
        self.admin.put(f"/productos/{hipo}", json={"codigo": p["codigo"], "nombre": p["nombre"], "tipo": p["tipo"],
                                                   "unidad": p["unidad"], "stock_minimo": 0, "usa_lotes": True})
        self.mov(hipo, 50, almacen=self.mp, lote="QS-1")
        lote = self.admin.get(f"/productos/{hipo}/lotes", params={"almacen_id": self.mp}).json()["con_stock"][0]
        self.assertEqual(self.admin.get(f"/productos/{hipo}/lotes", params={"almacen_id": self.pt}).json()["con_stock"], [])
        r = self.mov(hipo, -10, "venta", almacen=self.pt, lote_id=lote["id"], estado=400)
        self.assertIn("Stock insuficiente en Producto terminado", r["detail"])
        self.trasladar(hipo, 15, self.mp, self.pt, estado=400)            # falta decir qué lote
        self.trasladar(hipo, 15, self.mp, self.pt, lote_id=lote["id"])
        self.mov(hipo, -10, "venta", almacen=self.pt, lote_id=lote["id"])
        en_pt = self.admin.get(f"/productos/{hipo}/lotes", params={"almacen_id": self.pt}).json()["con_stock"]
        self.assertEqual([(l["codigo"], l["stock"]) for l in en_pt], [("QS-1", 5)])

    def test_conteo_por_almacen(self):
        sal = self.crear_producto(codigo="INS-2", nombre="Sal")
        self.mov(sal, 30, almacen=self.mp)
        self.mov(sal, 10, almacen=self.pt)
        r = self.admin.post("/conteo", json={"almacen_id": self.pt,
                                             "lineas": [{"producto_id": sal, "esperado": 10, "contado": 7}]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((self.en(sal, self.mp), self.en(sal, self.pt), self.stock(sal)), (30, 7, 37))
        r = self.admin.post("/conteo", json={"almacen_id": self.mp,
                                             "lineas": [{"producto_id": sal, "esperado": 37, "contado": 30}]})
        self.assertEqual(r.status_code, 409)                               # lo esperado es por almacén

    def test_desactivar_almacenes(self):
        sal = self.crear_producto(codigo="INS-2", nombre="Sal")
        self.mov(sal, 5, almacen=self.pt)
        r = self.admin.post(f"/almacenes/{self.pt}/activo", json={"activo": False})
        self.assertIn("todavía tiene stock", r.json()["detail"])
        self.trasladar(sal, 5, self.pt, self.mp)
        self.assertEqual(self.admin.post(f"/almacenes/{self.pt}/activo", json={"activo": False}).status_code, 200)
        self.mov(sal, 1, almacen=self.pt, estado=400)                      # desactivado: no recibe movimientos
        self.assertEqual(self.admin.post(f"/almacenes/{self.principal}/activo", json={"activo": False}).status_code, 200)
        r = self.admin.post(f"/almacenes/{self.mp}/activo", json={"activo": False})   # sería el último activo
        self.assertIn("al menos un almacén activo", r.json()["detail"])

    def test_importar_con_almacen(self):
        archivo = excel.escribir_xlsx([{"nombre": "Productos", "filas": [
            ["Código", "Nombre", "Stock actual", "Almacén"],
            ["E-1", "Envase 1 L", 500, "Materia prima"],
            ["E-2", "Etiqueta", 300, "Bodega X"]]}])
        datos = {"nombre": "p.xlsx", "archivo": base64.b64encode(archivo).decode()}
        r = self.admin.post("/productos/importar", json=datos).json()
        self.assertIn("el almacén «Bodega X» no existe", r["filas"][1]["errores"][0])
        archivo = excel.escribir_xlsx([{"nombre": "Productos", "filas": [
            ["Código", "Nombre", "Stock actual", "Almacén"], ["E-1", "Envase 1 L", 500, "materia prima"]]}])
        r = self.admin.post("/productos/importar", json={**datos, "archivo": base64.b64encode(archivo).decode(),
                                                          "confirmar": True})
        self.assertEqual(r.status_code, 200, r.text)
        e1 = next(p for p in self.admin.get("/productos").json() if p["codigo"] == "E-1")
        self.assertEqual(e1["stock_almacenes"].get(str(self.mp)), 500)
