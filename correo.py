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
from email.utils import formataddr, make_msgid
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
    # Reporte de estado al proveedor de la app (solo datos técnicos y de uso)
    "reporte_activo": False,
    "reporte_destino": "",
    "reporte_frecuencia": "semanal",   # semanal o diaria
    "reporte_ultimo": None,            # fecha ISO del último envío correcto
    "reporte_error": None,
}

LOGO = Path(__file__).parent / "static" / "recursos" / "logo-gva.jpg"
LOGO_CID = "logo-empresa"
HECHO_POR = "GVA · Technological Solution"


def marca_por_defecto() -> dict:
    """Marca de quien hizo la app; main.py la reemplaza por la de la empresa cuando está configurada."""
    return {"nombre": "Technological Solution", "logo": LOGO.read_bytes() if LOGO.exists() else None,
            "logo_tipo": "image/jpeg", "logo_fondo": "oscuro", "propia": False}


# main.py asigna aquí una función que devuelve la marca de la empresa
obtener_marca = marca_por_defecto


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


class ErrorCorreo(Exception):
    pass


def armar_mensaje(asunto: str, texto: str, html: str, config: dict) -> EmailMessage:
    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    marca = obtener_marca()
    mensaje["From"] = formataddr((f"Inventario · {marca['nombre']}", config["usuario"]))
    mensaje["To"] = ", ".join(config["destinatarios"])
    mensaje["Message-ID"] = make_msgid(domain="inventario-gva")
    mensaje.set_content(texto)
    mensaje.add_alternative(html, subtype="html")
    # El logo va dentro del correo: se ve siempre, sin depender de internet ni de la red del local
    if marca["logo"]:
        tipo, subtipo = marca["logo_tipo"].split("/")
        mensaje.get_payload()[1].add_related(marca["logo"], tipo, subtipo, cid=f"<{LOGO_CID}>")
    return mensaje


def enviar(asunto: str, texto: str, html: str, config: dict | None = None):
    """Envía un correo a los destinatarios. Lanza ErrorCorreo con un mensaje entendible si falla."""
    config = config or leer()
    if not config["usuario"] or not config["clave"]:
        raise ErrorCorreo("Falta el correo que envía o su contraseña de aplicación")
    if not config["destinatarios"]:
        raise ErrorCorreo("No hay destinatarios")
    mensaje = armar_mensaje(asunto, texto, html, config)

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


# ---------- Contenido de los correos ----------
# Tablas y estilos en línea: es lo que muestran bien Gmail, Outlook y los celulares.
COLORES = {"agotado": ("#B91C1C", "#FEE2E2", "Agotado"), "bajo": ("#B45309", "#FEF3C7", "Bajo el mínimo")}


def _cantidad(n: float) -> str:
    return f"{n:,.2f}".rstrip("0").rstrip(".") if n % 1 else f"{n:,.0f}"


def _plantilla(titulo: str, resumen: str, cuerpo_html: str, enlace: str, texto_boton: str,
               pie: str | None = None) -> str:
    """Estructura común: encabezado con el logo, título, contenido, botón y pie."""
    fecha = datetime.now().strftime("%d/%m/%Y a las %H:%M")
    marca = obtener_marca()
    nombre = escape(marca["nombre"])
    oscuro = marca["logo_fondo"] == "oscuro"
    fondo_cab, color_cab = ("#000000", "#C7D2FE") if oscuro else ("#FFFFFF", "#4B5563")
    logo = (f'<img src="cid:{LOGO_CID}" height="44" alt="{nombre}" style="display:block;border:0;height:44px;'
            f'width:auto;max-width:200px">' if marca["logo"] else f'<b style="font-size:18px;color:{color_cab}">{nombre}</b>')
    hecho_por = (f"<br>Sistema de inventario por {escape(HECHO_POR)}." if marca["propia"] else "")
    boton = (f"""<tr><td class="px" style="padding:4px 32px 28px">
        <a href="{escape(enlace)}" style="display:inline-block;background:#4F46E5;color:#ffffff;font-weight:bold;
           font-size:14px;padding:12px 26px;border-radius:6px;text-decoration:none">{escape(texto_boton)}</a>
      </td></tr>""" if enlace else "")
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>@media (max-width:480px){{.px{{padding-left:18px!important;padding-right:18px!important}}.solo-pc{{display:none!important}}}}</style></head>
<body style="margin:0;padding:0;background:#EEF0F5">
<span style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(resumen)}</span>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#EEF0F5;padding:24px 12px">
<tr><td align="center">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
         style="max-width:600px;background:#ffffff;border-radius:10px;overflow:hidden;font-family:Arial,Helvetica,sans-serif;color:#1F2937">
    <tr><td class="px" style="background:{fondo_cab};padding:16px 32px;border-bottom:1px solid #E5E7EB">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
        <td>{logo}</td>
        <td class="solo-pc" align="right" style="color:{color_cab};font-size:11px;letter-spacing:2px;font-weight:bold">{nombre.upper()}</td>
      </tr></table>
    </td></tr>
    <tr><td style="height:4px;line-height:4px;font-size:0;background:#4F46E5;background-image:linear-gradient(90deg,#8B5CF6,#3B82F6,#38BDF8)">&nbsp;</td></tr>
    <tr><td class="px" style="padding:28px 32px 4px">
      <div style="font-size:12px;color:#6B7280;text-transform:uppercase;letter-spacing:1px">Sistema de inventario</div>
      <h1 style="margin:6px 0 0;font-size:22px;line-height:1.3;color:#111827">{escape(titulo)}</h1>
    </td></tr>
    <tr><td class="px" style="padding:14px 32px 18px;font-size:15px;line-height:1.55">{cuerpo_html}</td></tr>
    {boton}
    <tr><td class="px" style="background:#F7F8FA;border-top:1px solid #E5E7EB;padding:16px 32px;font-size:12px;line-height:1.5;color:#6B7280">
      Enviado automáticamente el {fecha} por el sistema de inventario de {nombre}.<br>
      {pie or "Recibes este correo porque estás en la lista de avisos. Un administrador puede cambiarla en "
             "<b>Ajustes &rsaquo; Avisos por correo</b>."}{hecho_por}
    </td></tr>
  </table>
</td></tr></table>
</body></html>"""


def _tabla(alertas: list[dict]) -> str:
    """Productos con su stock actual, mínimo, cuánto falta para llegar al mínimo y estado."""
    celda = "padding:10px 8px;border-bottom:1px solid #E5E7EB;font-size:14px"
    cab = ("padding:8px;border-bottom:2px solid #111827;font-size:11px;color:#6B7280;"
           "text-transform:uppercase;letter-spacing:.5px")
    filas = []
    for a in alertas:
        color, fondo, nombre = COLORES[a["estado"]]
        falta = max(a["stock_minimo"] - a["stock"], 0)
        filas.append(f"""<tr>
          <td style="{celda}"><b>{escape(a["producto"])}</b><br><span style="font-size:12px;color:#6B7280">{escape(a["codigo"])}</span>
            <span style="display:inline-block;margin-left:4px;padding:1px 6px;border-radius:4px;font-size:11px;
              font-weight:bold;color:{color};background:{fondo};white-space:nowrap">{nombre}</span></td>
          <td style="{celda};text-align:right;white-space:nowrap"><b>{_cantidad(a["stock"])}</b> {escape(a["unidad"])}</td>
          <td style="{celda};text-align:right;white-space:nowrap;color:#6B7280">{_cantidad(a["stock_minimo"])}</td>
          <td style="{celda};text-align:right;white-space:nowrap"><b>{_cantidad(falta)}</b> {escape(a["unidad"])}</td>
        </tr>""")
    return f"""<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:6px 0 4px">
      <tr><td style="{cab}">Producto</td><td style="{cab};text-align:right">Stock</td>
          <td style="{cab};text-align:right">Mínimo</td><td style="{cab};text-align:right">Falta</td></tr>
      {"".join(filas)}
    </table>"""


def _texto_alertas(alertas: list[dict]) -> str:
    return "\n".join(
        f"- {a['producto']} ({a['codigo']}): quedan {_cantidad(a['stock'])} {a['unidad']}, mínimo "
        f"{_cantidad(a['stock_minimo'])}, faltan {_cantidad(max(a['stock_minimo'] - a['stock'], 0))}. "
        f"{COLORES[a['estado']][2]}"
        for a in alertas)


def correo_alertas(alertas: list[dict], enlace: str = "") -> tuple[str, str, str]:
    """Asunto, texto y HTML del aviso de stock bajo (uno o varios productos)."""
    agotados = [a for a in alertas if a["estado"] == "agotado"]
    if len(alertas) == 1:
        a = alertas[0]
        asunto = (f"Producto agotado: {a['producto']}" if agotados
                  else f"Stock bajo: {a['producto']} ({_cantidad(a['stock'])} {a['unidad']})")
        titulo = f"{a['producto']} se agotó" if agotados else f"{a['producto']} quedó bajo el mínimo"
        intro = ("Este producto se quedó sin stock. Conviene reponerlo cuanto antes para no detener "
                 "la producción ni las ventas." if agotados
                 else "Este producto bajó de su stock mínimo. Te recomendamos programar su reposición.")
    else:
        n = len(agotados)
        asunto = f"{len(alertas)} productos necesitan reposición" + (
            f" ({n} {'agotado' if n == 1 else 'agotados'})" if n else "")
        titulo = f"{len(alertas)} productos necesitan reposición"
        intro = ("Estos productos bajaron de su stock mínimo" +
                 (f"; {n} de ellos {'está agotado' if n == 1 else 'están agotados'}" if n else "") +
                 ". Te recomendamos programar su reposición.")
    cuerpo = (f'<p style="margin:0 0 14px">{escape(intro)}</p>' + _tabla(alertas) +
              '<p style="margin:14px 0 0;font-size:13px;color:#6B7280">“Falta” es lo que hay que reponer para '
              'volver al mínimo. En la app, el reporte <b>Pedido sugerido</b> agrupa lo pendiente por proveedor.</p>')
    destino = f"{enlace}/reportes" if enlace else ""
    texto = (f"{titulo}\n\n{intro}\n\n{_texto_alertas(alertas)}\n\n" +
             (f"Ver el detalle: {destino}\n\n" if destino else "") +
             f"Aviso automático del sistema de inventario de {obtener_marca()['nombre']}.")
    return asunto, texto, _plantilla(titulo, intro, cuerpo, destino, "Ver stock bajo")


def correo_problemas_copias(problemas: list[str], enlace: str = "") -> tuple[str, str, str]:
    """Aviso de que las copias de seguridad corren riesgo (copia externa que falla, disco casi lleno)."""
    asunto = f"Revisa las copias de seguridad del inventario · {obtener_marca()['nombre']}"
    titulo = "Las copias de seguridad necesitan atención"
    intro = "Encontramos algo que pone en riesgo la información del inventario:"
    lista = "".join(f'<li style="margin:0 0 8px">{escape(p)}</li>' for p in problemas)
    cuerpo = (f'<p style="margin:0 0 12px">{escape(intro)}</p><ul style="margin:0 0 12px;padding-left:20px">{lista}</ul>'
              '<p style="margin:0;font-size:13px;color:#6B7280">Revísalo en <b>Ajustes &rsaquo; Seguridad</b>. '
              'Este aviso se repite una vez por día mientras el problema siga.</p>')
    destino = f"{enlace}/admin#seguridad" if enlace else ""
    texto = (f"{titulo}\n\n{intro}\n" + "".join(f"- {p}\n" for p in problemas) +
             (f"\nRevísalo aquí: {destino}\n" if destino else "\nRevísalo en Ajustes > Seguridad.\n") +
             f"\nAviso automático del sistema de inventario de {obtener_marca()['nombre']}.")
    return asunto, texto, _plantilla(titulo, intro, cuerpo, destino, "Abrir Ajustes")


def correo_activacion(enlace: str = "", estado: dict | None = None) -> tuple[str, str, str]:
    """Confirmación de que los avisos quedaron activos, con el estado actual del inventario.

    estado = {"productos": productos activos, "alertas": [productos bajo el mínimo o agotados]}"""
    estado = estado or {"productos": 0, "alertas": []}
    alertas = estado["alertas"]
    agotados = sum(1 for a in alertas if a["estado"] == "agotado")
    bajos = len(alertas) - agotados
    asunto = f"Avisos de inventario activados · {obtener_marca()['nombre']}"
    titulo = "Los avisos de stock están activos"
    intro = ("Desde ahora recibirás un correo cada vez que un producto quede bajo su stock mínimo o se agote. "
             "Si varios bajan al mismo tiempo, llegará un solo aviso con todos.")

    def cifra(valor, etiqueta, color):
        return (f'<td width="33%" style="padding:12px 14px;border:1px solid #E5E7EB;border-radius:6px">'
                f'<div style="font-size:26px;font-weight:bold;color:{color}">{valor}</div>'
                f'<div style="font-size:12px;color:#6B7280">{etiqueta}</div></td>')

    cuerpo = (f'<p style="margin:0 0 20px">{escape(intro)}</p>'
              '<div style="font-size:12px;color:#6B7280;text-transform:uppercase;letter-spacing:1px;margin-bottom:6px">'
              'Estado actual del inventario</div>'
              '<table role="presentation" width="100%" cellpadding="0" cellspacing="6" style="margin:0 0 10px"><tr>'
              + cifra(estado["productos"], "Productos activos", "#111827")
              + cifra(bajos, "Bajo el mínimo", "#B45309" if bajos else "#111827")
              + cifra(agotados, "Agotados", "#B91C1C" if agotados else "#111827") + "</tr></table>")
    if alertas:
        cuerpo += '<p style="margin:10px 0 6px">Estos productos ya necesitan reposición:</p>' + _tabla(alertas)
        texto_estado = "Estos productos ya necesitan reposición:\n" + _texto_alertas(alertas)
    else:
        cuerpo += '<p style="margin:10px 0 0;color:#047857"><b>Todo el stock está sobre el mínimo.</b></p>'
        texto_estado = "Todo el stock está sobre el mínimo."
    texto = (f"{titulo}\n\n{intro}\n\nEstado actual: {estado['productos']} productos activos, "
             f"{bajos} bajo el mínimo, {agotados} {'agotado' if agotados == 1 else 'agotados'}.\n{texto_estado}\n\n" +
             (f"Abrir el inventario: {enlace}\n\n" if enlace else "") +
             f"Aviso automático del sistema de inventario de {obtener_marca()['nombre']}.")
    return asunto, texto, _plantilla(titulo, intro, cuerpo, enlace, "Abrir el inventario")


# ---------- Reporte de estado al proveedor ----------
def correo_reporte(datos: dict) -> tuple[str, str, str]:
    """datos = {"empresa", "periodo", "secciones": [(título, [(etiqueta, valor, alerta)])], "errores": [...]}"""
    alertas = [etq for _t, filas in datos["secciones"] for etq, _v, alerta in filas if alerta]
    asunto = f"Reporte de estado · {datos['empresa']}" + (f" · {len(alertas)} por revisar" if alertas else " · todo en orden")
    titulo = f"Reporte de estado: {datos['empresa']}"
    resumen = ("Hay puntos por revisar: " + ", ".join(alertas)) if alertas else "Todo en orden."
    celda = "padding:8px 6px;border-bottom:1px solid #E5E7EB;font-size:14px;vertical-align:top"
    partes = [f'<p style="margin:0 0 14px">{escape(resumen)} Período: {escape(datos["periodo"])}.</p>']
    texto = [titulo, "", resumen, f"Período: {datos['periodo']}", ""]
    for nombre, filas in datos["secciones"]:
        partes.append(f'<div style="font-size:12px;color:#6B7280;text-transform:uppercase;letter-spacing:1px;'
                      f'margin:18px 0 4px">{escape(nombre)}</div><table role="presentation" width="100%" '
                      f'cellpadding="0" cellspacing="0" style="border-collapse:collapse">')
        texto.append(nombre.upper())
        for etiqueta, valor, alerta in filas:
            color = "color:#B45309;font-weight:bold" if alerta else "color:#111827"
            marca = " (revisar)" if alerta else ""
            partes.append(f'<tr><td style="{celda};color:#6B7280">{escape(etiqueta)}</td>'
                          f'<td style="{celda};{color};text-align:right">{escape(str(valor))}{marca}</td></tr>')
            texto.append(f"- {etiqueta}: {valor}{marca}")
        partes.append("</table>")
        texto.append("")
    if datos["errores"]:
        partes.append('<div style="font-size:12px;color:#6B7280;text-transform:uppercase;letter-spacing:1px;margin:18px 0 4px">'
                      'Errores recientes</div>' + "".join(
                          f'<div style="font-family:Consolas,monospace;font-size:12px;background:#F7F8FA;padding:6px 8px;'
                          f'margin:4px 0;border-radius:4px;word-break:break-all">{escape(e)}</div>' for e in datos["errores"]))
        texto += ["ERRORES RECIENTES"] + [f"- {e}" for e in datos["errores"]] + [""]
    texto.append("Reporte automático. No incluye productos, cantidades ni precios.")
    pie = ("Reporte automático de estado. Solo incluye datos técnicos y de uso: no lleva productos, cantidades ni precios. "
           "La empresa puede apagarlo en <b>Ajustes &rsaquo; Reporte a tu proveedor</b>.")
    return asunto, "\n".join(texto), _plantilla(titulo, resumen, "".join(partes), "", "", pie=pie)
