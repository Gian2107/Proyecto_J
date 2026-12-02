"""Categorías de productos: para agrupar y filtrar («Detergentes», «Envases»…)."""
import base64

from base import PruebaBase
import excel


class TestCategorias(PruebaBase):
    def crear(self, codigo, nombre, categoria=None, **extra):
        datos = {"codigo": codigo, "nombre": nombre, "unidad": "kg", "stock_minimo": 0, "tipo": "insumo", **extra}
        if categoria is not None:
            datos["categoria"] = categoria
        r = self.admin.post("/productos", json=datos)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def test_crear_editar_y_listar(self):
        a = self.crear("DET-1", "Lavavajilla", "  Detergentes  ")
        self.assertEqual(self.producto(a)["categoria"], "Detergentes")
        b = self.crear("DET-2", "Detergente en polvo", "detergentes")       # se une a la que ya existe
        self.assertEqual(self.producto(b)["categoria"], "Detergentes")
        c = self.crear("ENV-1", "Pote 500 g", "envases")                     # nueva: con mayúscula inicial
        self.assertEqual(self.producto(c)["categoria"], "Envases")
        self.crear("SIN-1", "Sin categoría")
        self.assertEqual(self.admin.get("/categorias").json(),
                         [{"nombre": "Detergentes", "productos": 2}, {"nombre": "Envases", "productos": 1}])
        self.assertEqual(self.op.get("/categorias").status_code, 200)           # el operario también filtra

    def test_editar_sin_enviar_la_categoria_la_conserva(self):
        a = self.crear("DET-1", "Lavavajilla", "Detergentes")
        r = self.admin.put(f"/productos/{a}", json={"codigo": "DET-1", "nombre": "Lavavajilla 1 kg", "unidad": "kg",
                                                    "stock_minimo": 0, "tipo": "insumo"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.producto(a)["categoria"], "Detergentes")
        r = self.admin.put(f"/productos/{a}", json={"codigo": "DET-1", "nombre": "Lavavajilla 1 kg", "unidad": "kg",
                                                    "stock_minimo": 0, "tipo": "insumo", "categoria": "Limpieza"})
        self.assertEqual(self.producto(a)["categoria"], "Limpieza")
        self.assertIn("categoría: Detergentes → Limpieza", self.admin.get("/registro").json()["registro"][0]["descripcion"])

    def test_excel_lleva_la_categoria_y_se_puede_importar(self):
        self.crear("DET-1", "Lavavajilla", "Detergentes")
        exportado = excel.leer_tabla(self.admin.get("/productos/excel").content, "p.xlsx", "Productos")
        self.assertEqual(exportado[0][-1], "Categoría")
        self.assertEqual(exportado[1][-1], "Detergentes")

        titulos = ["Código", "Nombre", "Tipo", "Unidad", "Familia"]                # «Familia» también vale
        contenido = excel.escribir_xlsx([{"nombre": "Productos", "filas": [
            titulos, ["DET-1", "Lavavajilla", "Insumo", "kg", "limpieza"], ["DET-2", "Jabón", "Insumo", "kg", "DETERGENTES"]]}])
        r = self.admin.post("/productos/importar", json={"nombre": "p.xlsx", "confirmar": True,
                                                         "archivo": base64.b64encode(contenido).decode()})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("categoría: Detergentes → Limpieza", r.json()["filas"][0]["cambios"])
        por_codigo = {p["codigo"]: p["categoria"] for p in self.admin.get("/productos").json()}
        self.assertEqual(por_codigo, {"DET-1": "Limpieza", "DET-2": "Detergentes"})

    def test_largo_maximo(self):
        r = self.admin.post("/productos", json={"codigo": "X-1", "nombre": "X", "categoria": "a" * 61})
        self.assertEqual(r.status_code, 422)
