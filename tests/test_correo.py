"""Avisos por correo. Se usa un servidor de correo falso: no se envía nada de verdad."""
import smtplib
from unittest import mock

from base import PruebaBase, main
import correo

ENVIADOS = []


class ServidorFalso:
    """Imita smtplib.SMTP: guarda los mensajes en vez de enviarlos."""
    clave_correcta = "abcdabcdabcdabcd"

    def __init__(self, servidor, puerto, timeout=None, **_):
        self.servidor, self.puerto = servidor, puerto

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def starttls(self, context=None):
        pass

    def login(self, usuario, clave):
        if clave != self.clave_correcta:
            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

    def send_message(self, mensaje):
        ENVIADOS.append(mensaje)


CONFIG = {"activo": True, "servidor": "smtp.gmail.com", "puerto": 587, "usuario": "inventario@gmail.com",
          "clave": "abcd abcd abcd abcd", "destinatarios": "jefe@gmail.com, compras@empresa.pe",
          "enlace": "192.168.18.34:8000"}


class TestAvisosPorCorreo(PruebaBase):
    def setUp(self):
        super().setUp()
        correo.guardar({})
        ENVIADOS.clear()
        main.alertas_pendientes.clear()
        parche = mock.patch.object(correo.smtplib, "SMTP", ServidorFalso)
        parche.start()
        self.addCleanup(parche.stop)

    def configurar(self, estado=200, **cambios):
        r = self.admin.put("/correo", json={**CONFIG, **cambios})
        self.assertEqual(r.status_code, estado, r.text)
        return r.json()

    def test_la_clave_nunca_se_muestra(self):
        r = self.configurar()
        self.assertNotIn("clave", r)
        self.assertTrue(r["clave_guardada"])
        self.assertEqual(r["destinatarios"], ["jefe@gmail.com", "compras@empresa.pe"])
        self.assertEqual(r["enlace"], "http://192.168.18.34:8000")
        self.assertNotIn("clave", self.admin.get("/correo").json())
        self.assertEqual(correo.leer()["clave"], "abcdabcdabcdabcd")      # se guardó sin espacios

    def test_editar_sin_clave_conserva_la_guardada(self):
        self.configurar()
        self.configurar(clave=None, destinatarios="otro@gmail.com")
        self.assertEqual(correo.leer()["clave"], "abcdabcdabcdabcd")

    def test_validaciones(self):
        self.configurar(400, destinatarios="jefe@gmail.com, no-es-correo")
        self.configurar(400, usuario="inventario")
        self.configurar(400, destinatarios="")                               # activo sin destinatarios
        self.configurar(activo=False, destinatarios="")                      # desactivado sí se puede
        self.assertEqual(self.op.get("/correo").status_code, 403)
        self.assertEqual(self.op.put("/correo", json=CONFIG).status_code, 403)

    def test_correo_de_prueba(self):
        self.configurar()
        r = self.admin.post("/correo/prueba")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(ENVIADOS[0]["To"], "jefe@gmail.com, compras@empresa.pe")
        self.assertEqual(ENVIADOS[0]["Subject"], "Avisos de inventario activados · Technological Solution")
        self.assertIsNotNone(correo.leer()["ultimo_envio"])

    def test_clave_incorrecta_da_un_mensaje_claro(self):
        self.configurar(clave="otra clave mala aa")
        r = self.admin.post("/correo/prueba")
        self.assertEqual(r.status_code, 400)
        self.assertIn("contraseña de aplicación no son correctos", r.json()["detail"])
        self.assertIn("no son correctos", correo.leer()["ultimo_error"])

    def test_aviso_agrupado_cuando_bajan_varios_productos(self):
        self.configurar()
        a = self.crear_producto(codigo="A", nombre="Harina", minimo=10)
        b = self.crear_producto(codigo="B", nombre="Azucar", minimo=5)
        self.mover(a, 20)
        self.mover(b, 8)
        self.mover(a, -15, "venta")      # queda bajo el mínimo
        self.mover(b, -8, "venta")       # se agota
        self.mover(a, 2)                  # sigue bajo: no es una alerta nueva
        main.enviar_alertas_pendientes()  # en la app esto ocurre solo, unos segundos después
        self.assertEqual(len(ENVIADOS), 1)
        mensaje = ENVIADOS[0]
        self.assertEqual(mensaje["Subject"], "2 productos necesitan reposición (1 agotado)")
        texto = mensaje.get_body(("plain",)).get_content()
        self.assertIn("- Azucar (B): quedan 0 kg, mínimo 5, faltan 5. Agotado", texto)
        self.assertIn("- Harina (A): quedan 5 kg, mínimo 10, faltan 5. Bajo el mínimo", texto)
        self.assertIn("http://192.168.18.34:8000/reportes", texto)
        # El logo va incrustado en el correo
        self.assertIn("image/jpeg", [parte.get_content_type() for parte in mensaje.walk()])

    def test_confirmacion_incluye_el_estado_del_inventario(self):
        self.configurar()
        a = self.crear_producto(codigo="A", nombre="Harina", minimo=10)
        b = self.crear_producto(codigo="B", nombre="Azucar", minimo=5)
        self.mover(a, 4)
        self.mover(b, 2)
        self.mover(b, -2, "consumo en producción")          # se acabó (uno sin movimientos sería «nuevo», no agotado)
        ENVIADOS.clear()
        self.admin.post("/correo/prueba")
        texto = ENVIADOS[0].get_body(("plain",)).get_content()
        self.assertIn("Estado actual: 2 productos activos, 1 bajo el mínimo, 1 agotado.", texto)
        self.assertIn("- Azucar (B): quedan 0 kg", texto)
        self.assertIn("- Harina (A): quedan 4 kg, mínimo 10, faltan 6", texto)

    def test_desactivado_no_envia(self):
        self.configurar(activo=False)
        a = self.crear_producto(minimo=10)
        self.mover(a, 20)
        self.mover(a, -15, "venta")
        main.enviar_alertas_pendientes()
        self.assertEqual(ENVIADOS, [])

    def test_si_falla_queda_anotado_y_la_app_sigue(self):
        self.configurar(clave="clave mala clave mala")
        a = self.crear_producto(minimo=10)
        self.mover(a, 20)
        self.mover(a, -15, "venta")      # el movimiento se registra aunque el correo falle
        main.enviar_alertas_pendientes()
        self.assertEqual(self.stock(a), 5)
        self.assertIn("no son correctos", correo.leer()["ultimo_error"])
