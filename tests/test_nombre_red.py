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

    def test_paquete_armado_para_gastar_cpu(self):
        """Auditoría: cientos de preguntas que apuntan a una región larga de etiquetas costaban ~1 s de CPU."""
        region = b"\x01a" * 2000 + b"\x00"
        punteros = (b"\xc0\x0c" + struct.pack("!HH", 1, 1)) * 900
        paquete = struct.pack("!HHHHHH", 1, 0, 901, 0, 0, 0) + region + struct.pack("!HH", 1, 1) + punteros
        inicio = time.perf_counter()
        self.assertEqual(nombre_red.preguntas(paquete)[1], [])
        poco = struct.pack("!HHHHHH", 1, 0, 16, 0, 0, 0) + region + struct.pack("!HH", 1, 1) + punteros[:15 * 6]
        self.assertEqual(nombre_red.preguntas(poco)[1], [])            # nombre de más de 255: roto
        self.assertLess(time.perf_counter() - inicio, 0.05)
        adelante = struct.pack("!HHHHHH", 1, 0, 1, 0, 0, 0) + b"\xc0\x20" + struct.pack("!HH", 1, 1) + b"\x00" * 30
        self.assertEqual(nombre_red.preguntas(adelante)[1], [])         # puntero hacia adelante: roto

    def test_una_respuesta_que_falla_no_apaga_el_nombre(self):
        """Auditoría: responder a un origen raro lanzaba un error que cerraba el socket por 30 segundos."""
        anunciador = nombre_red.Anunciador("inventario")
        enviados = []

        class SocketFalso:
            def sendto(self, datos, destino):
                if destino[0] == "10.0.0.9":
                    raise OSError(10022, "argumento no válido")
                enviados.append(destino)

        anunciador.sock = socket_falso = SocketFalso()
        pregunta = consulta("inventario.local")
        anunciador.atender(pregunta, ("255.255.255.255", 40000), "10.0.0.5")   # difusión: no se responde
        anunciador.atender(pregunta, ("127.0.0.1", 0), "10.0.0.5")             # puerto 0: no se responde
        anunciador.atender(pregunta, ("10.0.0.9", 40000), "10.0.0.5")          # falla el envío: no pasa nada
        anunciador.atender(pregunta, ("10.0.0.7", 40000), "10.0.0.5")
        self.assertEqual(enviados, [("10.0.0.7", 40000)])
        self.assertIs(anunciador.sock, socket_falso)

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
