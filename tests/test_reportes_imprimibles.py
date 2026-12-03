"""Reportes para imprimir o guardar en PDF."""
from base import PruebaBase, pagina_con_scripts, TestClient, main


class TestReportesImprimibles(PruebaBase):
    def test_pide_iniciar_sesion(self):
        r = TestClient(main.app).get("/reporte?tipo=inventario", follow_redirects=False)
        self.assertEqual(r.status_code, 307)
        self.assertEqual(r.headers["location"], "/login")

    def test_pagina_del_reporte(self):
        for tipo in ("inventario", "stock-bajo", "movimientos", "compras"):
            with self.subTest(tipo):
                r = self.op.get(f"/reporte?tipo={tipo}")
                self.assertEqual(r.status_code, 200)
                self.assertIn("Imprimir o guardar PDF", r.text)

    def test_las_paginas_tienen_su_boton(self):
        botones = {"/": "/reporte?tipo=inventario", "/reportes": "/reporte?tipo=stock-bajo",
                   "/historial": 'tipo: "movimientos"', "/compras": "/reporte?tipo=compras"}
        for pagina, enlace in botones.items():
            with self.subTest(pagina):
                self.assertIn(enlace, pagina_con_scripts(self.admin, pagina))
