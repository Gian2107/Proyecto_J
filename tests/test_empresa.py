"""Marca de la empresa cliente y configuración del primer uso."""
import base64
import struct
import zlib
from unittest import mock

from base import PruebaBase, TestClient, engine, main, pagina_con_scripts
from database import Base
import correo


def png(ancho=4, alto=2) -> bytes:
    """PNG mínimo válido (blanco), para no depender de archivos."""
    fila = b"\x00" + b"\xff\xff\xff" * ancho
    trozo = lambda tipo, datos: (struct.pack(">I", len(datos)) + tipo + datos
                                 + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(fila * alto)) + trozo(b"IEND", b""))


B64 = lambda datos: base64.b64encode(datos).decode()
EMPRESA = {"nombre": "Limpieza Total S.A.C.", "nombre_corto": "Limpieza", "ruc": "20123456789",
           "direccion": "Av. Industrial 123, Lima", "telefono": "01 555 1234"}


class TestMarcaEmpresa(PruebaBase):
    def test_sin_configurar_se_ve_la_marca_gva(self):
        m = TestClient(main.app).get("/marca").json()     # público: lo usa el inicio de sesión
        self.assertEqual((m["configurada"], m["nombre"], m["logo_propio"]), (False, "Technological Solution", False))
        r = TestClient(main.app).get("/marca/logo")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/jpeg"))
        self.assertEqual(TestClient(main.app).get("/manifest.json").json()["short_name"], "Inventario GVA")

    def test_admin_guarda_datos_y_logo(self):
        r = self.admin.put("/empresa", json=EMPRESA)
        self.assertEqual(r.status_code, 200, r.text)
        logo = png()
        iconos = {str(t): B64(png(t, t)) for t in (64, 180, 192, 512)}
        r = self.admin.put("/empresa/logo", json={"imagen": "data:image/png;base64," + B64(logo),
                                                   "fondo": "claro", "iconos": iconos})
        self.assertEqual(r.status_code, 200, r.text)

        publico = TestClient(main.app)
        m = publico.get("/marca").json()
        self.assertEqual((m["nombre"], m["ruc"], m["logo_fondo"], m["logo_propio"]),
                         ("Limpieza Total S.A.C.", "20123456789", "claro", True))
        self.assertEqual(publico.get("/marca/logo").content, logo)
        self.assertEqual(publico.get("/marca/icono/192").content, base64.b64decode(iconos["192"]))
        manifiesto = publico.get("/manifest.json").json()
        self.assertEqual((manifiesto["name"], manifiesto["short_name"]), ("Inventario · Limpieza Total S.A.C.", "Limpieza"))
        self.assertEqual(publico.get("/favicon.ico").content, base64.b64decode(iconos["64"]))

        # Quitar el logo vuelve a los íconos de siempre, pero se queda el nombre
        self.admin.delete("/empresa/logo")
        m = publico.get("/marca").json()
        self.assertEqual((m["nombre"], m["logo_propio"]), ("Limpieza Total S.A.C.", False))
        self.assertEqual(publico.get("/marca/icono/192").headers["content-type"], "image/png")

    def test_validaciones(self):
        self.assertEqual(self.op.put("/empresa", json=EMPRESA).status_code, 403)
        self.assertEqual(self.op.get("/empresa").status_code, 403)
        self.assertEqual(self.admin.put("/empresa", json={**EMPRESA, "nombre": "  "}).status_code, 400)
        self.assertIn("11 números", self.admin.put("/empresa", json={**EMPRESA, "ruc": "123"}).json()["detail"])
        # Logo antes de poner el nombre de la empresa
        self.assertEqual(self.admin.put("/empresa/logo", json={"imagen": B64(png())}).status_code, 400)
        self.admin.put("/empresa", json=EMPRESA)
        malos = [
            {"imagen": B64(b"<svg onload=alert(1)>")},                       # no es una imagen admitida
            {"imagen": "esto no es base64!!"},
            {"imagen": B64(png()), "fondo": "rojo"},
            {"imagen": B64(png()), "iconos": {"64": B64(b"\xff\xd8\xff" + b"0" * 20)}},   # ícono que no es PNG
        ]
        for datos in malos:
            with self.subTest(datos=str(datos)[:60]):
                self.assertEqual(self.admin.put("/empresa/logo", json=datos).status_code, 400)
        self.assertEqual(TestClient(main.app).get("/marca/icono/100").status_code, 404)

    def test_los_correos_llevan_la_marca_de_la_empresa(self):
        self.assertEqual(correo.obtener_marca()["nombre"], "Technological Solution")
        self.admin.put("/empresa", json=EMPRESA)
        marca = correo.obtener_marca()
        self.assertEqual((marca["nombre"], marca["logo"], marca["propia"]), ("Limpieza Total S.A.C.", None, True))
        asunto, _, html = correo.correo_activacion()
        self.assertEqual(asunto, "Avisos de inventario activados · Limpieza Total S.A.C.")
        self.assertIn("GVA · Technological Solution", html)       # quién hizo el sistema, en el pie
        self.assertNotIn("cid:", html)                              # sin logo: solo el nombre
        self.admin.put("/empresa/logo", json={"imagen": B64(png()), "fondo": "claro"})
        _, _, html = correo.correo_alertas([{"producto": "Lejía", "codigo": "L1", "unidad": "L", "stock": 0,
                                            "stock_minimo": 5, "estado": "agotado"}])
        self.assertIn("cid:logo-empresa", html)
        self.assertIn("background:#FFFFFF", html)                  # logo claro: encabezado blanco


class TestPrimerUso(PruebaBase):
    def setUp(self):
        super().setUp()
        with engine.begin() as con:                                # app recién instalada: sin nadie
            for tabla in reversed(Base.metadata.sorted_tables):
                con.execute(tabla.delete())
        self.nuevo = TestClient(main.app)

    def datos(self, **cambios):
        return {"empresa": EMPRESA, "nombre": "María Gómez", "username": " MGomez ", "clave": "clave1234", **cambios}

    def test_sin_usuarios_lleva_a_la_bienvenida(self):
        r = self.nuevo.get("/login", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (307, "/bienvenida"))
        r = self.nuevo.get("/bienvenida")
        self.assertEqual(r.status_code, 200)
        self.assertIn("configuracion-inicial", pagina_con_scripts(self.nuevo, "/bienvenida"))

    def test_configura_empresa_y_administrador(self):
        r = self.nuevo.post("/configuracion-inicial", json=self.datos(
            logo={"imagen": B64(png()), "fondo": "transparente"}))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["username"], "mgomez")
        yo = self.nuevo.get("/me").json()                          # ya quedó con la sesión iniciada
        self.assertEqual((yo["nombre"], yo["rol"]), ("María Gómez", "admin"))
        m = self.nuevo.get("/marca").json()
        self.assertEqual((m["nombre"], m["logo_fondo"]), ("Limpieza Total S.A.C.", "transparente"))
        # Ya no se puede volver a configurar, ni entrar a la bienvenida
        otro = TestClient(main.app)
        self.assertEqual(otro.post("/configuracion-inicial", json=self.datos(username="intruso")).status_code, 409)
        self.assertEqual(otro.get("/bienvenida", follow_redirects=False).headers["location"], "/login")
        self.assertEqual(self.entrar("mgomez").get("/me").status_code, 200)

    def test_datos_invalidos_no_crean_nada(self):
        for cambios in ({"clave": "corta"}, {"username": "con espacio"}, {"empresa": {**EMPRESA, "nombre": ""}},
                        {"logo": {"imagen": B64(b"no es imagen")}}):
            with self.subTest(cambios=str(cambios)[:50]):
                self.assertEqual(self.nuevo.post("/configuracion-inicial", json=self.datos(**cambios)).status_code, 400)
        self.assertEqual(self.nuevo.get("/bienvenida").status_code, 200)   # sigue sin configurar
        self.assertFalse(TestClient(main.app).get("/marca").json()["configurada"])
