"""Nombre fijo en la red (inventario.local): respuestas mDNS."""
import os
import socket
import struct
import time
import unittest

import nombre_red


def consulta(nombre: str, tipo: int = 1, ident: int = 0x1234) -> bytes:
    return (struct.pack("!HHHHHH", ident, 0, 1, 0, 0, 0) + nombre_red._nombre_bytes(nombre)
            + struct.pack("!HH", tipo, 1))


class TestPaquetes(unittest.TestCase):
    def test_lee_la_pregunta(self):
        ident, lista = nombre_red.preguntas(consulta("Inventario.local"))
        self.assertEqual((ident, lista), (0x1234, [("inventario.local", 1, 1)]))

    def test_ignora_respuestas_y_paquetes_rotos(self):
        self.assertEqual(nombre_red.preguntas(nombre_red.respuesta("inventario", "10.0.0.5"))[1], [])
        self.assertEqual(nombre_red.preguntas(b"\x00\x01")[1], [])
        self.assertEqual(nombre_red.preguntas(consulta("inventario.local")[:-6])[1], [])
        # Puntero que se apunta a sí mismo: no se queda dando vueltas
        bucle = struct.pack("!HHHHHH", 1, 0, 1, 0, 0, 0) + b"\xc0\x0c" + struct.pack("!HH", 1, 1)
        self.assertEqual(nombre_red.preguntas(bucle)[1], [])

    def test_respuesta_con_la_ip(self):
        r = nombre_red.respuesta("inventario", "192.168.18.22", 7, con_pregunta=True)
        ident, banderas, preg, resp = struct.unpack_from("!HHHH", r)
        self.assertEqual((ident, banderas & 0x8000, preg, resp), (7, 0x8000, 1, 1))
        self.assertEqual(socket.inet_ntoa(r[-4:]), "192.168.18.22")

    def test_sin_nombre_no_se_anuncia(self):
        anterior = os.environ.pop("INVENTARIO_NOMBRE_RED", None)
        try:
            self.assertIsNone(nombre_red.direccion(8000))
            os.environ["INVENTARIO_NOMBRE_RED"] = "Inventario.local"
            self.assertEqual(nombre_red.direccion(8000), "http://inventario.local:8000")
        finally:
            os.environ.pop("INVENTARIO_NOMBRE_RED", None)
            if anterior is not None:
                os.environ["INVENTARIO_NOMBRE_RED"] = anterior


@unittest.skipUnless(nombre_red.ip_local(), "sin red")
class TestEnLaRed(unittest.TestCase):
    def test_responde_por_la_red(self):
        anunciador = nombre_red.Anunciador(f"prueba-{os.getpid()}")
        import threading
        threading.Thread(target=anunciador.correr, daemon=True).start()
        try:
            time.sleep(3)
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(nombre_red.ip_local()))
            s.sendto(consulta(anunciador.completo), (nombre_red.GRUPO, nombre_red.PUERTO))
            datos, _ = s.recvfrom(9000)
            s.close()
            self.assertEqual(socket.inet_ntoa(datos[-4:]), nombre_red.ip_local())
            # Otro nombre: no contesta
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(1.5)
            s.sendto(consulta("otro-equipo.local"), (nombre_red.GRUPO, nombre_red.PUERTO))
            with self.assertRaises(socket.timeout):
                s.recvfrom(9000)
            s.close()
        finally:
            anunciador.parar.set()


if __name__ == "__main__":
    unittest.main()
