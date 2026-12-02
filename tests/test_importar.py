"""Importar y exportar productos con Excel."""
import base64

from base import PruebaBase
import excel

TITULOS = ["Código", "Nombre", "Tipo", "Unidad", "Stock mínimo", "Stock actual", "Costo (S/)", "Precio (S/)", "Proveedor"]


def xlsx(*filas, titulos=TITULOS) -> bytes:
    return excel.escribir_xlsx([{"nombre": "Productos", "filas": [titulos, *filas]}])


class TestImportarProductos(PruebaBase):
    def subir(self, contenido: bytes, confirmar=False, nombre="productos.xlsx", estado=200, cliente=None):
        r = (cliente or self.admin).post("/productos/importar", json={
            "nombre": nombre, "archivo": base64.b64encode(contenido).decode(), "confirmar": confirmar})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_revisar_no_guarda_nada(self):
        r = self.subir(xlsx(["ins-001", "Hipoclorito de sodio", "Insumo", "kg", 50, 120, 3.5, "", "Químicos del Sur"]))
        self.assertEqual(r["cuenta"], {"nuevo": 1, "actualizar": 0, "igual": 0, "error": 0})
        self.assertEqual(r["filas"][0]["codigo"], "INS-001")
        self.assertIn("120 kg de inventario inicial", r["filas"][0]["notas"][0])
        self.assertEqual(r["proveedores_nuevos"], ["Químicos del Sur"])
        self.assertFalse(r["guardado"])
        self.assertEqual(self.admin.get("/productos").json(), [])

    def test_importar_crea_productos_stock_y_proveedores(self):
        archivo = xlsx(["INS-001", "Hipoclorito de sodio", "", "kg", 50, 120, "3,50", "", "Químicos del Sur"],
                       ["PT-001", "Lejía 1 L", "Producto terminado", "unidad", 100, "", "", "S/ 4.90", ""],
                       ["", "", "", "", "", "", "", "", ""])                       # fila vacía: se ignora
        r = self.subir(archivo, confirmar=True)
        self.assertTrue(r["guardado"])
        productos = {p["codigo"]: p for p in self.admin.get("/productos").json()}
        hipo, lejia = productos["INS-001"], productos["PT-001"]
        self.assertEqual((hipo["tipo"], hipo["stock"], hipo["stock_minimo"], hipo["costo"]), ("insumo", 120, 50, 3.5))
        self.assertEqual((lejia["tipo"], lejia["stock"], lejia["precio"]), ("terminado", 0, 4.9))
        self.assertEqual(hipo["valor"], 420)                                        # 120 kg × S/ 3.50
        movimiento = self.movimientos()[0]
        self.assertEqual((movimiento["motivo"], movimiento["cantidad"]), ("inventario inicial", 120))
        proveedores = self.admin.get("/proveedores").json()
        self.assertEqual([p["nombre"] for p in proveedores], ["Químicos del Sur"])
        self.assertEqual(hipo["proveedor_id"], proveedores[0]["id"])

    def test_actualiza_existentes_sin_tocar_su_stock(self):
        a = self.crear_producto(codigo="INS-001", nombre="Hipoclorito", minimo=10)
        self.mover(a, 30)
        self.crear_producto(codigo="INS-002", nombre="Soda cáustica", minimo=5)
        archivo = xlsx(["INS-001", "Hipoclorito de sodio 10%", "", "", 40, 99, "", "", ""],
                       ["ins-002", "", "", "", "", "", "", "", ""])                # celdas vacías: no cambia nada
        r = self.subir(archivo)
        self.assertEqual(r["cuenta"], {"nuevo": 0, "actualizar": 1, "igual": 1, "error": 0})
        fila = r["filas"][0]
        self.assertEqual(fila["cambios"], ["nombre: Hipoclorito → Hipoclorito de sodio 10%", "stock mínimo: 10 → 40"])
        self.assertIn("el stock no se cambia (hoy hay 30)", fila["notas"][0])
        self.subir(archivo, confirmar=True)
        p = self.producto(a)
        self.assertEqual((p["nombre"], p["stock_minimo"], p["stock"]), ("Hipoclorito de sodio 10%", 40, 30))

    def test_errores_impiden_importar(self):
        self.crear_producto(codigo="X-1")
        archivo = xlsx(["A-1", "", "", "", "", "", "", "", ""],                     # nuevo sin nombre
                       ["A-2", "Detergente", "Envase raro", "", "", "", "", "", ""],
                       ["A-3", "Ácido", "", "", "-5", "", "", "", ""],
                       ["A-4", "Cera", "", "", "", "muchos", "", "", ""],
                       ["A-4", "Cera otra vez", "", "", "", "", "", "", ""],
                       ["A-5", "Bien", "", "", "", "", "", "", ""])
        r = self.subir(archivo)
        errores = {f["fila"]: f["errores"] for f in r["filas"] if f["errores"]}
        self.assertEqual(errores[2], ["falta el nombre"])
        self.assertIn("no válido", errores[3][0])
        self.assertEqual(errores[4], ["el stock mínimo no puede ser negativo"])
        self.assertIn("no es un número", errores[5][0])
        self.assertIn("repetido (también en la fila 5)", errores[6][0])
        self.assertEqual(r["cuenta"]["nuevo"], 1)
        r = self.subir(archivo, confirmar=True, estado=400)
        self.assertIn("5 filas con errores", r["detail"])
        self.assertEqual(len(self.admin.get("/productos").json()), 1)            # no se guardó nada

    def test_archivos_y_columnas(self):
        # CSV con punto y coma, como lo guarda Excel en español, y títulos con otros nombres
        csv = "Cod;Descripción;Cantidad;Costo unitario\nL-1;Lejía;10;2,5\n".encode("cp1252")
        r = self.subir(csv, nombre="lista.csv")
        self.assertEqual(r["cuenta"]["nuevo"], 1)
        self.assertEqual(r["columnas"], ["codigo", "nombre", "stock", "costo"])
        # Títulos en otra fila (con un título arriba)
        archivo = excel.escribir_xlsx([{"nombre": "Hoja1", "filas": [
            ["Inventario de Clorandina"], [], ["Código", "Nombre"], ["L-1", "Lejía"]]}])
        r = self.subir(archivo)
        self.assertEqual(r["cuenta"]["nuevo"], 1)
        self.assertEqual(r["filas"][0]["fila"], 4)                              # el número de fila de Excel
        self.assertIn("Código", self.subir(xlsx(["a", "b"], titulos=["Uno", "Dos"]), estado=400)["detail"])
        self.assertIn(".xlsx", self.subir(b"\xd0\xcf\x11\xe0 viejo", nombre="viejo.xls", estado=400)["detail"])
        self.assertIn("no es un Excel", self.subir(b"PK\x03\x04 roto", estado=400)["detail"])
        self.assertIn("Usa un archivo", self.subir(b"%PDF-1.4", nombre="algo.pdf", estado=400)["detail"])

    def test_solo_el_administrador(self):
        self.subir(xlsx(["A", "B"]), cliente=self.op, estado=403)
        self.assertEqual(self.op.get("/productos/plantilla").status_code, 403)
        self.assertEqual(self.op.get("/productos/excel").status_code, 403)

    def test_plantilla_y_exportar_se_pueden_volver_a_subir(self):
        r = self.admin.get("/productos/plantilla")
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r.headers["content-type"])
        self.assertEqual(excel.leer_xlsx(r.content, "Productos"), [TITULOS + ["Categoría"]])
        self.assertIn("Cómo llenar", excel.leer_xlsx(r.content, "Instrucciones")[0][0])

        a = self.crear_producto(codigo="001", nombre="Lejía", minimo=5)
        self.mover(a, 12.5)
        r = self.admin.get("/productos/excel")
        filas = excel.leer_xlsx(r.content, "Productos")
        self.assertEqual(filas[1][:6], ["001", "Lejía", "Insumo", "kg", "5", "12.5"])   # el código conserva sus ceros
        # Volver a subir lo exportado sin cambios: no hay nada que importar
        r = self.subir(r.content)
        self.assertEqual(r["cuenta"], {"nuevo": 0, "actualizar": 0, "igual": 1, "error": 0})
        self.assertIn("nada que importar", self.subir(self.admin.get("/productos/excel").content,
                                                       confirmar=True, estado=400)["detail"])
