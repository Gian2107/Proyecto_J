import hashlib
import hmac
import secrets

ITERACIONES = 200_000


def hashear_clave(clave: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, ITERACIONES)
    return f"{sal.hex()}${h.hex()}"


def verificar_clave(clave: str, guardada: str) -> bool:
    try:
        sal_hex, h_hex = guardada.split("$")
        sal = bytes.fromhex(sal_hex)
    except ValueError:
        return False
    h = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal, ITERACIONES)
    return hmac.compare_digest(h.hex(), h_hex)


def nuevo_token() -> str:
    return secrets.token_urlsafe(32)