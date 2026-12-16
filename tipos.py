"""Tipo fijo de cada movimiento (compra, venta, produccion…), separado del texto del motivo.

El motivo es lo que se muestra y puede llevar detalle («merma: vencido», «consumo en producción: 100
Lavavajilla», «traslado a Planta»). Los reportes y cálculos usan el TIPO: si un día cambia cómo se escribe
un motivo, los reportes no se rompen.

Las mismas reglas sirven para clasificar un movimiento nuevo (Python) y para completar los que ya
estaban en la base (SQL), así nunca dan resultados distintos.
"""

# (tipo, «igual» o «empieza», texto del motivo). Se revisan en orden: la primera que coincide gana.
REGLAS = (
    ("mezcla", "empieza", "mezcla separada"),
    ("fallas", "empieza", "devolución con fallas"),
    ("devolucion", "igual", "devolución"),
    ("compra", "igual", "compra"),
    ("venta", "igual", "venta"),
    ("produccion", "igual", "producción terminada"),
    ("consumo", "empieza", "consumo en producción"),
    ("reproceso", "empieza", "reprocesado en producción"),
    ("conteo", "empieza", "ajuste por conteo físico"),
    ("merma", "empieza", "merma"),
    ("ajuste", "igual", "ajuste"),
    ("inicial", "igual", "inventario inicial"),
    ("traslado", "empieza", "traslado "),
)
OTRO = "otro"
TIPOS = tuple(t for t, _c, _x in REGLAS) + (OTRO,)


def tipo_de_motivo(motivo: str | None) -> str:
    m = (motivo or "").strip().lower()
    for tipo, como, texto in REGLAS:
        if (m == texto) if como == "igual" else m.startswith(texto):
            return tipo
    return OTRO


def caso_sql(columna: str = "motivo") -> str:
    """La misma clasificación en SQL (SQLite), para completar los movimientos que ya estaban."""
    def literal(s: str) -> str:
        return "'" + s.replace("'", "''") + "'"
    partes = []
    for tipo, como, texto in REGLAS:
        cond = (f"lower(trim({columna})) = {literal(texto)}" if como == "igual"
                else f"substr(lower(trim({columna})), 1, {len(texto)}) = {literal(texto)}")
        partes.append(f"WHEN {cond} THEN {literal(tipo)}")
    return "CASE " + " ".join(partes) + f" ELSE {literal(OTRO)} END"
