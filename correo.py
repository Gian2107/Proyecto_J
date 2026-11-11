"""Avisos por correo: configuración y envío.

La configuración (incluida la contraseña de aplicación) se guarda en correo.json,
junto a inventario.db. Ese archivo NO se sube a GitHub (está en .gitignore).
Solo usa la librería estándar de Python: no hace falta instalar nada.
"""
import json
import os
import smtplib
import socket
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from pathlib import Path

RUTA = Path(os.environ.get("INVENTARIO_CORREO", Path(__file__).parent / "correo.json"))

DEFECTO = {
    "activo": False,
    "servidor": "smtp.gmail.com",
    "puerto": 587,
    "usuario": "",
    "clave": "",
    "destinatarios": [],
    "enlace": "",
    "ultimo_envio": None,
    "ultimo_error": None,
}


def leer() -> dict:
    try:
        return {**DEFECTO, **json.loads(RUTA.read_text(encoding="utf-8"))}
    except (FileNotFoundError, ValueError):
        return dict(DEFECTO)


def guardar(config: dict):
    RUTA.write_text(json.dumps({**DEFECTO, **config}, ensure_ascii=False, indent=2), encoding="utf-8")


def anotar(error: str | None):
    """Guarda cómo salió el último envío, para mostrarlo en la pantalla."""
    config = leer()
    if error:
        config["ultimo_error"] = f"{datetime.now():%d/%m/%Y %H:%M}: {error}"
    else:
        config["ultimo_envio"] = datetime.now().strftime("%d/%m/%Y %H:%M")
        config["ultimo_error"] = None
    guardar(config)


def enviar(asunto: str, texto: str, html: str, config: dict | None = None):
    """Envía un correo a los destinatarios. Lanza ErrorCorreo con un mensaje entendible si falla."""
    config = config or leer()
    if not config["usuario"] or not config["clave"]:
        raise ErrorCorreo("Falta el correo que envía o su contraseña de aplicación")
    if not config["destinatarios"]:
        raise ErrorCorreo("No hay destinatarios")

    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje["From"] = formataddr(("Inventario GVA", config["usuario"]))
    mensaje["To"] = ", ".join(config["destinatarios"])
    mensaje.set_content(texto)
    mensaje.add_alternative(html, subtype="html")

    contexto = ssl.create_default_context()
    try:
        if int(config["puerto"]) == 465:
            conexion = smtplib.SMTP_SSL(config["servidor"], 465, timeout=20, context=contexto)
        else:
            conexion = smtplib.SMTP(config["servidor"], int(config["puerto"]), timeout=20)
            conexion.starttls(context=contexto)
        with conexion:
            conexion.login(config["usuario"], config["clave"])
            conexion.send_message(mensaje)
    # El orden importa: SMTPException es un tipo de OSError
    except smtplib.SMTPAuthenticationError:
        raise ErrorCorreo("El correo o la contraseña de aplicación no son correctos")
    except smtplib.SMTPException as e:
        raise ErrorCorreo(f"El servidor de correo rechazó el envío: {e}")
    except (socket.gaierror, OSError):
        raise ErrorCorreo("No se pudo conectar con el servidor de correo. Revisa el servidor, el puerto y el internet.")


class ErrorCorreo(Exception):
    pass


# ---------- Contenido de los correos ----------
def _plantilla(titulo: str, cuerpo_html: str, enlace: str) -> str:
    boton = (f'<p style="margin:24px 0 0"><a href="{escape(enlace)}" style="background:#6D7CF8;color:#fff;'
             'padding:10px 18px;border-radius:999px;text-decoration:none;font-weight:600">Abrir el inventario</a></p>'
             if enlace else "")
    return f"""<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#111827">
  <div style="background:#0B0D24;color:#EEF0FF;padding:18px 22px;border-radius:12px 12px 0 0">
    <div style="font-size:12px;letter-spacing:.08em;color:#A3A8D4">INVENTARIO GVA · TECHNOLOGICAL SOLUTION</div>
    <div style="font-size:20px;font-weight:700;margin-top:4px">{escape(titulo)}</div>
  </div>
  <div style="border:1px solid #D9DEE7;border-top:none;padding:18px 22px;border-radius:0 0 12px 12px">
    {cuerpo_html}{boton}
    <p style="margin:24px 0 0;font-size:12px;color:#6B7280">Aviso automático del sistema de inventario.</p>
  </div>
</div>"""


def correo_alertas(alertas: list[dict], enlace: str = "") -> tuple[str, str, str]:
    """Asunto, texto y HTML para una o varias alertas de stock."""
    agotados = [a for a in alertas if a["estado"] == "agotado"]
    if len(alertas) == 1:
        a = alertas[0]
        asunto = (f"Se agotó {a['producto']}" if a["estado"] == "agotado"
                  else f"Stock bajo: {a['producto']} ({a['stock']:g} {a['unidad']})")
    else:
        asunto = f"{len(alertas)} productos necesitan reposición" + (
            f" ({len(agotados)} {'agotado' if len(agotados) == 1 else 'agotados'})" if agotados else "")

    filas_texto, filas_html = [], []
    for a in alertas:
        estado = "AGOTADO" if a["estado"] == "agotado" else "Bajo el mínimo"
        filas_texto.append(f"- {a['codigo']} {a['producto']}: {a['stock']:g} {a['unidad']} "
                           f"(mínimo {a['stock_minimo']:g}). {estado}")
        color = "#B91C1C" if a["estado"] == "agotado" else "#B45309"
        filas_html.append(
            f'<tr><td style="padding:6px 8px;border-bottom:1px solid #E5E7EB">{escape(a["producto"])}'
            f'<br><span style="font-size:12px;color:#6B7280">{escape(a["codigo"])}</span></td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #E5E7EB;text-align:right;white-space:nowrap">'
            f'<b>{a["stock"]:g}</b> {escape(a["unidad"])}<br><span style="font-size:12px;color:#6B7280">mínimo {a["stock_minimo"]:g}</span></td>'
            f'<td style="padding:6px 8px;border-bottom:1px solid #E5E7EB;color:{color};font-weight:600">{estado}</td></tr>')

    texto = ("Estos productos necesitan reposición:\n\n" + "\n".join(filas_texto) +
             (f"\n\nAbrir el inventario: {enlace}" if enlace else "") + "\n\nAviso automático del sistema de inventario.")
    tabla = ('<p style="margin:0 0 12px">Estos productos necesitan reposición:</p>'
             '<table style="width:100%;border-collapse:collapse;font-size:14px">' + "".join(filas_html) + "</table>")
    return asunto, texto, _plantilla(asunto, tabla, enlace)


def correo_prueba(enlace: str = "") -> tuple[str, str, str]:
    asunto = "Prueba de avisos del inventario"
    texto = ("Si recibiste este correo, los avisos de stock bajo están bien configurados.\n\n"
             "Te llegará un aviso cada vez que un producto quede bajo su mínimo o se agote.")
    html = ('<p style="margin:0">Si recibiste este correo, los avisos de stock bajo están bien configurados.</p>'
            '<p>Te llegará un aviso cada vez que un producto quede bajo su mínimo o se agote.</p>')
    return asunto, texto, _plantilla(asunto, html, enlace)
