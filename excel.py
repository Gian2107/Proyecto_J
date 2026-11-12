"""Archivos de Excel (.xlsx) y CSV sin librerías extra.

Un .xlsx es un .zip con archivos XML adentro: para escribir se arma ese zip y para leer
se abre y se recorren las celdas de la hoja. Alcanza para la plantilla de productos.
"""
import csv
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

PRINCIPAL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_PAQ = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": PRINCIPAL, "rel": REL_PAQ}

MAX_DESCOMPRIMIDO = 40_000_000   # protege de archivos "bomba" que crecen al descomprimir


class ArchivoInvalido(ValueError):
    pass


# ---------- Escribir ----------
# Estilos: 0 normal · 1 encabezado (blanco sobre violeta) · 2 texto con salto de línea · 3 título · 4 texto (@)
ESTILOS = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="{PRINCIPAL}">
<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF6D28D9"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>'''


def columna(n: int) -> str:
    """0 → A, 25 → Z, 26 → AA"""
    letras = ""
    n += 1
    while n:
        n, resto = divmod(n - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _celda(ref: str, valor, estilo: int) -> str:
    s = f' s="{estilo}"' if estilo else ""
    if valor is None or valor == "":
        return f'<c r="{ref}"{s}/>' if estilo else ""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        texto = escape(str(valor))
        return f'<c r="{ref}" t="inlineStr"{s}><is><t xml:space="preserve">{texto}</t></is></c>'
    return f'<c r="{ref}"{s}><v>{valor:g}</v></c>' if isinstance(valor, float) else f'<c r="{ref}"{s}><v>{valor}</v></c>'


def _hoja(h: dict) -> str:
    """h = {nombre, filas, anchos, encabezado (bool), texto (columnas con formato texto),
            listas: {índice de columna: [opciones]}, ajustar (bool: texto con saltos de línea)}"""
    filas = h["filas"]
    anchos = h.get("anchos", [])
    texto = set(h.get("texto", []))
    xml_cols = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{a}" customWidth="1"' + (' style="4"' if i in texto else "") + "/>"
        for i, a in enumerate(anchos))
    renglones = []
    for r, fila in enumerate(filas, 1):
        celdas = []
        for c, valor in enumerate(fila):
            if h.get("encabezado") and r == 1:
                estilo = 1
            elif h.get("titulo") and r == 1:
                estilo = 3
            elif h.get("ajustar"):
                estilo = 2
            else:
                estilo = 4 if c in texto else 0
            if c in texto and r > 1 and valor is not None:
                valor = str(valor)
            celdas.append(_celda(f"{columna(c)}{r}", valor, estilo))
        renglones.append(f'<row r="{r}">{"".join(celdas)}</row>')
    vista = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
             'state="frozen"/></sheetView></sheetViews>' if h.get("encabezado") else
             '<sheetViews><sheetView workbookViewId="0"/></sheetViews>')
    validaciones = ""
    if h.get("listas"):
        partes = [f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{columna(c)}2:{columna(c)}5000">'
                  f'<formula1>"{escape(",".join(opciones))}"</formula1></dataValidation>'
                  for c, opciones in h["listas"].items()]
        validaciones = f'<dataValidations count="{len(partes)}">{"".join(partes)}</dataValidations>'
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{PRINCIPAL}" '
            f'xmlns:r="{REL_DOC}">{vista}<sheetFormatPr defaultRowHeight="15"/>'
            f'{"<cols>" + xml_cols + "</cols>" if xml_cols else ""}<sheetData>{"".join(renglones)}</sheetData>'
            f'{validaciones}<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
            f'</worksheet>')


def escribir_xlsx(hojas: list[dict]) -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(1, len(hojas) + 1)) + '</Types>')
        z.writestr("_rels/.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL_PAQ}">'
                   f'<Relationship Id="rId1" Type="{REL_DOC}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{PRINCIPAL}" xmlns:r="{REL_DOC}">'
                   '<sheets>' + "".join(f'<sheet name="{escape(h["nombre"][:31])}" sheetId="{i}" r:id="rId{i}"/>'
                                        for i, h in enumerate(hojas, 1)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{REL_PAQ}">'
                   + "".join(f'<Relationship Id="rId{i}" Type="{REL_DOC}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                             for i in range(1, len(hojas) + 1))
                   + f'<Relationship Id="rId{len(hojas) + 1}" Type="{REL_DOC}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", ESTILOS)
        for i, h in enumerate(hojas, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _hoja(h))
    return salida.getvalue()


# ---------- Leer ----------
def _leer_parte(z: zipfile.ZipFile, nombre: str) -> ET.Element:
    info = z.getinfo(nombre)
    if info.file_size > MAX_DESCOMPRIMIDO:
        raise ArchivoInvalido("El archivo es demasiado grande")
    texto = z.read(nombre)
    if b"<!DOCTYPE" in texto[:2000] or b"<!ENTITY" in texto[:2000]:
        raise ArchivoInvalido("El archivo de Excel no es válido")
    return ET.fromstring(texto)


def _numero_a_texto(v: str) -> str:
    try:
        n = float(v)
    except ValueError:
        return v
    if n.is_integer() and abs(n) < 1e15:
        return str(int(n))
    return f"{n:.10g}"


def leer_xlsx(datos: bytes, hoja_preferida: str = "") -> list[list[str]]:
    """Devuelve las filas de la hoja (la que se llame hoja_preferida, o la primera) como texto."""
    try:
        z = zipfile.ZipFile(io.BytesIO(datos))
    except zipfile.BadZipFile:
        raise ArchivoInvalido("El archivo no es un Excel (.xlsx) válido")
    with z:
        nombres = set(z.namelist())
        if "xl/workbook.xml" not in nombres:
            raise ArchivoInvalido("El archivo no es un Excel (.xlsx) válido")
        if sum(i.file_size for i in z.infolist()) > MAX_DESCOMPRIMIDO * 2:
            raise ArchivoInvalido("El archivo es demasiado grande")
        libro = _leer_parte(z, "xl/workbook.xml")
        hojas = libro.findall("m:sheets/m:sheet", NS)
        if not hojas:
            raise ArchivoInvalido("El Excel no tiene hojas")
        elegida = next((h for h in hojas if h.get("name", "").strip().lower() == hoja_preferida.lower()), hojas[0])
        rid = elegida.get(f"{{{REL_DOC}}}id")
        relaciones = _leer_parte(z, "xl/_rels/workbook.xml.rels")
        destino = next((r.get("Target") for r in relaciones.findall("rel:Relationship", NS) if r.get("Id") == rid), None)
        if not destino:
            raise ArchivoInvalido("No se encontró la hoja del Excel")
        ruta = destino.lstrip("/") if destino.startswith("/") else "xl/" + destino
        if ruta not in nombres:
            raise ArchivoInvalido("No se encontró la hoja del Excel")

        compartidos = []
        if "xl/sharedStrings.xml" in nombres:
            for si in _leer_parte(z, "xl/sharedStrings.xml").findall("m:si", NS):
                partes = si.findall("m:t", NS) + si.findall("m:r/m:t", NS)
                compartidos.append("".join(t.text or "" for t in partes))

        filas: dict[int, dict[int, str]] = {}
        for fila in _leer_parte(z, ruta).iterfind("m:sheetData/m:row", NS):
            for c in fila.findall("m:c", NS):
                ref = c.get("r", "")
                m = re.match(r"([A-Z]+)(\d+)$", ref)
                if not m:
                    continue
                col = 0
                for letra in m.group(1):
                    col = col * 26 + ord(letra) - 64
                tipo, v = c.get("t", "n"), c.find("m:v", NS)
                if tipo == "inlineStr":
                    valor = "".join(t.text or "" for t in c.iter(f"{{{PRINCIPAL}}}t"))
                elif v is None or v.text is None:
                    continue
                elif tipo == "s":
                    i = int(v.text)
                    valor = compartidos[i] if 0 <= i < len(compartidos) else ""
                elif tipo in ("str", "b"):
                    valor = v.text
                elif tipo == "e":
                    valor = ""
                else:
                    valor = _numero_a_texto(v.text)
                filas.setdefault(int(m.group(2)), {})[col - 1] = valor
    if not filas:
        return []
    ancho = max(max(f) for f in filas.values() if f) + 1
    return [[filas.get(r, {}).get(c, "") for c in range(ancho)] for r in range(1, max(filas) + 1)]


def leer_csv(datos: bytes) -> list[list[str]]:
    """CSV guardado desde Excel: en Perú suele venir separado por punto y coma."""
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            texto = datos.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    primera = texto.split("\n", 1)[0]
    separador = ";" if primera.count(";") >= primera.count(",") else ","
    return [fila for fila in csv.reader(io.StringIO(texto), delimiter=separador)]


def leer_tabla(datos: bytes, nombre_archivo: str, hoja_preferida: str = "") -> list[list[str]]:
    if datos[:2] == b"PK":
        return leer_xlsx(datos, hoja_preferida)
    if nombre_archivo.lower().endswith(".xls"):
        raise ArchivoInvalido("Es un Excel antiguo (.xls). Ábrelo en Excel y guárdalo como .xlsx")
    if nombre_archivo.lower().endswith((".csv", ".txt")):
        return leer_csv(datos)
    raise ArchivoInvalido("Usa un archivo de Excel (.xlsx) o CSV")
