"""Nombre fijo en la red del local: los celulares abren http://inventario.local:8000 en vez de la IP.

La IP de la PC la reparte el router y puede cambiar (pasó de .34 a .22); el nombre no.
Funciona con mDNS, lo mismo que usan las impresoras y los Chromecast: cuando un equipo de la red
pregunta «¿quién es inventario.local?», esta PC responde con su IP actual. No sale nada a internet.
"""
import os
import socket
import struct
import threading
import time
from registro import log

GRUPO = "224.0.0.251"
PUERTO = 5353
TIPO_A = 1
TIPO_ANY = 255
CLASE_IN = 1
TTL = 120


def nombre_configurado() -> str:
    """El nombre sin «.local». Vacío si no se anuncia (pruebas, demo)."""
    return os.environ.get("INVENTARIO_NOMBRE_RED", "").strip().lower().removesuffix(".local")


def ip_local() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))   # no envía nada: solo elige la tarjeta de red
            ip = s.getsockname()[0]
            return None if ip.startswith(("127.", "169.254.")) else ip
    except OSError:
        return None


MAX_PREGUNTAS = 16    # una consulta real trae 1 o 2; más es un paquete armado para gastar CPU
MAX_NOMBRE = 255      # largo máximo de un nombre DNS


def _leer_nombre(datos: bytes, pos: int, saltos: int = 0) -> tuple[str, int]:
    """Lee un nombre DNS (con punteros comprimidos). Devuelve (nombre, posición siguiente)."""
    partes, largo_total = [], 0
    while True:
        if pos >= len(datos) or saltos > 20:
            raise ValueError("nombre roto")
        largo = datos[pos]
        if largo == 0:
            return ".".join(partes), pos + 1
        if largo & 0xC0 == 0xC0:
            destino = struct.unpack_from("!H", datos, pos)[0] & 0x3FFF
            if destino >= pos:       # un puntero solo puede ir hacia atrás: evita vueltas y trabajo de más
                raise ValueError("nombre roto")
            resto, _ = _leer_nombre(datos, destino, saltos + 1)
            if resto:
                partes.append(resto)
            if largo_total + len(resto) > MAX_NOMBRE:
                raise ValueError("nombre demasiado largo")
            return ".".join(partes), pos + 2
        largo_total += largo + 1
        if largo_total > MAX_NOMBRE:
            raise ValueError("nombre demasiado largo")
        partes.append(datos[pos + 1:pos + 1 + largo].decode("utf-8", "replace"))
        pos += 1 + largo


def preguntas(datos: bytes) -> tuple[int, list[tuple[str, int, int]]]:
    """(id, [(nombre, tipo, clase)]) de una consulta mDNS. Lista vacía si es una respuesta o está rota."""
    if len(datos) < 12:
        return 0, []
    ident, banderas, cantidad = struct.unpack_from("!HHH", datos)
    if banderas & 0x8000 or cantidad > MAX_PREGUNTAS:      # una respuesta de otro equipo, o un paquete armado
        return ident, []
    pos, lista = 12, []
    try:
        for _ in range(cantidad):
            nombre, pos = _leer_nombre(datos, pos)
            tipo, clase = struct.unpack_from("!HH", datos, pos)
            pos += 4
            lista.append((nombre.lower(), tipo, clase))
    except (ValueError, struct.error):
        return ident, []
    return ident, lista


def _nombre_bytes(nombre: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in nombre.split(".")) + b"\0"


def respuesta(nombre: str, ip: str, ident: int = 0, con_pregunta: bool = False) -> bytes:
    """Respuesta mDNS «nombre.local es esta IP». con_pregunta: para quien pregunta desde otro puerto
    (consulta «normal», no mDNS), que espera ver su id y su pregunta en la respuesta."""
    completo = _nombre_bytes(nombre + ".local")
    pregunta = completo + struct.pack("!HH", TIPO_A, CLASE_IN) if con_pregunta else b""
    cabecera = struct.pack("!HHHHHH", ident, 0x8400, 1 if con_pregunta else 0, 1, 0, 0)
    # Por mDNS: clase IN con el bit «esta es la única respuesta válida» (cache-flush, 0x8001).
    # A quien pregunta «normal» (Android lo hace así) se le responde como DNS común: clase IN sin ese bit
    # y vida corta; si no, descarta la respuesta y el nombre no abre.
    clase, ttl = (CLASE_IN, 10) if con_pregunta else (0x8001, TTL)
    registro = completo + struct.pack("!HHIH", TIPO_A, clase, ttl, 4) + socket.inet_aton(ip)
    return cabecera + pregunta + registro


def origen_valido(origen: tuple[str, int]) -> bool:
    """Se responde directo solo a un equipo normal: no a difusión (255.255.255.255), multidifusión,
    0.0.0.0 ni al puerto 0, que no existen como remitentes reales y hacen fallar el envío."""
    direccion, puerto = origen[0], origen[1]
    if not 0 < puerto < 65536:
        return False
    try:
        primer = int(direccion.split(".")[0])
    except (ValueError, IndexError):
        return False
    return direccion not in ("0.0.0.0", "255.255.255.255") and not 224 <= primer <= 239


class Anunciador:
    def __init__(self, nombre: str):
        self.nombre = nombre
        self.completo = nombre + ".local"
        self.sock = None
        self.ip_unida = None
        self.parar = threading.Event()

    def abrir(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # Windows también escucha en 5353
        s.bind(("", PUERTO))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        if hasattr(socket, "SIO_UDP_CONNRESET"):
            # Windows: si se le responde a un puerto cerrado, el siguiente recvfrom fallaría (WinError 10054)
            s.ioctl(socket.SIO_UDP_CONNRESET, False)
        s.settimeout(2)
        self.sock = s

    def unirse(self, ip: str):
        """Escucha el grupo mDNS en la tarjeta de red de esa IP (cuando cambia la IP, se vuelve a unir)."""
        if ip == self.ip_unida:
            return
        if self.ip_unida:
            try:
                self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP,
                                     socket.inet_aton(GRUPO) + socket.inet_aton(self.ip_unida))
            except OSError:
                pass
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GRUPO) + socket.inet_aton(ip))
        self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        self.ip_unida = ip
        self.anunciar(ip)

    def anunciar(self, ip: str):
        """Avisa a la red sin que nadie pregunte (al arrancar y al cambiar la IP), para borrar la IP vieja."""
        for _ in range(2):
            try:
                self.sock.sendto(respuesta(self.nombre, ip), (GRUPO, PUERTO))
            except OSError:
                pass
            time.sleep(1)

    def atender(self, datos: bytes, origen: tuple[str, int], ip: str):
        # Filtro barato antes de leer el paquete: una pregunta por nuestro nombre lo trae escrito
        if self.nombre.encode() not in datos.lower():
            return
        ident, lista = preguntas(datos)
        if not any(n == self.completo and t in (TIPO_A, TIPO_ANY) and c & 0x7FFF in (CLASE_IN, 255)
                   for n, t, c in lista):
            return
        try:
            if origen[1] != PUERTO:      # pregunta «normal» desde otro puerto: se le responde directo
                if not origen_valido(origen):
                    return
                self.sock.sendto(respuesta(self.nombre, ip, ident, con_pregunta=True), origen)
            else:
                self.sock.sendto(respuesta(self.nombre, ip), (GRUPO, PUERTO))
        except OSError:
            # No se pudo responder a ESTA pregunta (origen raro, equipo que ya no está): se sigue atendiendo.
            # Antes cerraba todo y el nombre dejaba de responder 30 segundos.
            pass

    def correr(self):
        ultimo_intento = 0.0
        while not self.parar.is_set():
            try:
                if self.sock is None:
                    if time.monotonic() - ultimo_intento < 30:
                        time.sleep(1)
                        continue
                    ultimo_intento = time.monotonic()
                    self.abrir()
                ip = ip_local()
                if not ip:
                    time.sleep(5)
                    continue
                self.unirse(ip)
                try:
                    datos, origen = self.sock.recvfrom(9000)
                except (socket.timeout, ConnectionResetError):
                    continue      # un aviso de «puerto cerrado» de otro equipo no es una falla del socket
                self.atender(datos, origen, ip)
            except OSError as e:
                # Sin red, la tarjeta cambió o el puerto no se pudo abrir: se reintenta más tarde
                log.warning(f"Nombre en la red: {e}")
                try:
                    if self.sock:
                        self.sock.close()
                except OSError:
                    pass
                self.sock, self.ip_unida = None, None


_activo: Anunciador | None = None


def iniciar() -> Anunciador | None:
    """Empieza a responder al nombre en un hilo aparte. No hace nada si no hay nombre configurado."""
    global _activo
    nombre = nombre_configurado()
    if not nombre or _activo:
        return _activo
    _activo = Anunciador(nombre)
    threading.Thread(target=_activo.correr, name="nombre-red", daemon=True).start()
    return _activo


def direccion(puerto: int) -> str | None:
    nombre = nombre_configurado()
    return f"http://{nombre}.local:{puerto}" if nombre else None
