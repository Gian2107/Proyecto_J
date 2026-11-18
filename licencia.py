"""Licencia de uso: a nombre de una empresa (nombre y RUC), opcionalmente atada a una PC y,
si es de demostración, con fecha de vencimiento.

La clave va firmada con Ed25519. Esta app solo tiene la clave PÚBLICA (puede comprobar firmas,
no crearlas). La clave privada la tiene solo quien vende la app, en privado/clave_privada.txt,
y se usa con herramientas/generar_licencia.py.

Formato de la clave: GVA1.<datos en base64>.<firma en base64>
"""
import base64
import hashlib
import json
import os
from datetime import date
from pathlib import Path

from database import RUTA_BD

# Clave pública con la que se comprueban las licencias (la escribe generar_licencia.py --crear-claves)
CLAVE_PUBLICA = "61c4cc80d377b6e2d01ac7bb847ab23555888785c8f8cbfeea44624aa5cfabe2"
PREFIJO = "GVA1"
ARCHIVO = RUTA_BD.parent / "licencia.txt"


class LicenciaInvalida(ValueError):
    pass


# ---------- Ed25519 (RFC 8032, implementación de referencia) ----------
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_raiz_menos_1 = pow(2, (_p - 1) // 4, _p)


def _sha512(datos: bytes) -> bytes:
    return hashlib.sha512(datos).digest()


def _sumar(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % _p, (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C, D = 2 * P[3] * Q[3] * _d % _p, 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F, G * H, F * G, E * H)


def _multiplicar(s: int, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _sumar(Q, P)
        P = _sumar(P, P)
        s >>= 1
    return Q


def _iguales(P, Q) -> bool:
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _recuperar_x(y: int, signo: int):
    if y >= _p:
        return None
    x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p)
    if x2 == 0:
        return None if signo else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _raiz_menos_1 % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != signo:
        x = _p - x
    return x


_gy = 4 * pow(5, _p - 2, _p) % _p
_gx = _recuperar_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _comprimir(P) -> bytes:
    zinv = pow(P[2], _p - 2, _p)
    x, y = P[0] * zinv % _p, P[1] * zinv % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _descomprimir(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    signo = y >> 255
    y &= (1 << 255) - 1
    x = _recuperar_x(y, signo)
    return None if x is None else (x, y, 1, x * y % _p)


def _expandir(secreto: bytes):
    h = _sha512(secreto)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def _modulo_L(datos: bytes) -> int:
    return int.from_bytes(_sha512(datos), "little") % _L


def publica_de(secreto: bytes) -> bytes:
    return _comprimir(_multiplicar(_expandir(secreto)[0], _G))


def firmar(secreto: bytes, mensaje: bytes) -> bytes:
    a, prefijo = _expandir(secreto)
    A = _comprimir(_multiplicar(a, _G))
    r = _modulo_L(prefijo + mensaje)
    Rs = _comprimir(_multiplicar(r, _G))
    s = (r + _modulo_L(Rs + A + mensaje) * a) % _L
    return Rs + int.to_bytes(s, 32, "little")


def verificar_firma(publica: bytes, mensaje: bytes, firma: bytes) -> bool:
    if len(publica) != 32 or len(firma) != 64:
        return False
    A, R = _descomprimir(publica), _descomprimir(firma[:32])
    if not A or not R:
        return False
    s = int.from_bytes(firma[32:], "little")
    if s >= _L:
        return False
    h = _modulo_L(firma[:32] + publica + mensaje)
    return _iguales(_multiplicar(s, _G), _sumar(R, _multiplicar(h, A)))


# ---------- La PC ----------
def codigo_equipo() -> str:
    """Código de esta PC (se lo dicta el cliente al vendedor si la licencia va atada a la PC)."""
    base = os.environ.get("INVENTARIO_EQUIPO", "")   # solo para pruebas
    if not base:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                base = winreg.QueryValueEx(k, "MachineGuid")[0]
        except OSError:
            base = os.environ.get("COMPUTERNAME", "desconocido")
    h = hashlib.sha256(("gva-inventario:" + base).encode()).hexdigest()[:12].upper()
    return f"{h[:4]}-{h[4:8]}-{h[8:]}"


# ---------- Claves de licencia ----------
def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def _desde_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def crear_clave(secreto: bytes, datos: dict) -> str:
    """Solo la usa el generador de licencias (necesita la clave privada)."""
    contenido = json.dumps(datos, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return f"{PREFIJO}.{_b64(contenido)}.{_b64(firmar(secreto, contenido))}"


def leer_clave(clave: str, publica: str | None = None) -> dict:
    """Comprueba la firma, la PC y el vencimiento. Devuelve los datos o lanza LicenciaInvalida."""
    publica = publica if publica is not None else CLAVE_PUBLICA
    if not publica:
        raise LicenciaInvalida("Esta copia de la app no tiene clave pública para comprobar licencias")
    partes = "".join(clave.split()).split(".")   # se ignoran espacios y saltos de línea al pegar
    if len(partes) != 3 or partes[0] != PREFIJO:
        raise LicenciaInvalida("Eso no es una clave de licencia. Cópiala completa, empieza con GVA1.")
    try:
        contenido, firma = _desde_b64(partes[1]), _desde_b64(partes[2])
    except (ValueError, TypeError):
        raise LicenciaInvalida("La clave está incompleta o tiene letras cambiadas")
    if not verificar_firma(bytes.fromhex(publica), contenido, firma):
        raise LicenciaInvalida("La clave no es válida: está incompleta o fue modificada")
    datos = json.loads(contenido)
    if datos.get("equipo") and datos["equipo"] != codigo_equipo():
        raise LicenciaInvalida(f"Esta licencia es para otra computadora (código {datos['equipo']}). "
                               f"El código de esta PC es {codigo_equipo()}.")
    if datos.get("vence") and date.fromisoformat(datos["vence"]) < date.today():
        raise LicenciaInvalida(f"La licencia de demostración venció el {date.fromisoformat(datos['vence']):%d/%m/%Y}")
    return datos


def requerida() -> bool:
    """La versión instalada exige licencia; la copia de desarrollo no."""
    return os.environ.get("INVENTARIO_LICENCIA") == "1"


_cache: dict = {}


def estado() -> dict:
    """Licencia guardada en esta instalación y si sirve (se recalcula si cambia el archivo o el día)."""
    llave = (ARCHIVO.stat().st_mtime_ns if ARCHIVO.exists() else None, date.today(), requerida(), CLAVE_PUBLICA)
    if _cache.get("llave") != llave:
        _cache.update(llave=llave, valor=_calcular_estado())
    return dict(_cache["valor"])


def _calcular_estado() -> dict:
    base = {"requerida": requerida(), "valida": False, "equipo": codigo_equipo(), "mensaje": ""}
    if not ARCHIVO.exists():
        base["mensaje"] = "Falta activar la licencia" if requerida() else ""
        return base
    try:
        datos = leer_clave(ARCHIVO.read_text(encoding="utf-8"))
    except LicenciaInvalida as e:
        return {**base, "mensaje": str(e)}
    dias = (date.fromisoformat(datos["vence"]) - date.today()).days if datos.get("vence") else None
    return {**base, "valida": True, "empresa": datos["empresa"], "ruc": datos.get("ruc", ""),
            "atada_a_pc": bool(datos.get("equipo")), "vence": datos.get("vence"), "dias_restantes": dias,
            "emitida": datos.get("emitida"), "soporte": datos.get("soporte", "")}


def guardar(clave: str) -> dict:
    datos = leer_clave(clave)
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVO.write_text("".join(clave.split()), encoding="utf-8")
    _cache.clear()
    return datos
