"""Redondeo de cantidades y dinero, en un solo lugar.

round() de Python redondea «a la par» (round(0.125, 2) = 0.12) y además trabaja sobre el valor binario
del número (round(2.675, 2) = 2.67, porque 2.675 se guarda como 2.67499999…). Para dinero se espera lo
que hace un contador: la mitad sube (0.125 → 0.13, 2.675 → 2.68). Aquí se redondea con Decimal a partir
del número tal como se escribe (repr), así el resultado es el que una persona espera.
"""
from decimal import ROUND_HALF_UP, Decimal

DEC_DINERO = 2     # montos en soles: valor del inventario, compras, ventas, totales
DEC_COSTO = 4      # costo o precio por unidad (puede ser de céntimos por gramo)
DEC_CANTIDAD = 6   # cantidades (kg, L, unidades) y fracciones de presentaciones


def redondear(valor: float | int | None, decimales: int) -> float:
    if valor is None:
        return 0.0
    numero = Decimal(repr(float(valor)))
    if not numero.is_finite():
        return float(valor)
    return float(numero.quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP))


def dinero(valor) -> float:
    return redondear(valor, DEC_DINERO)


def costo(valor) -> float:
    return redondear(valor, DEC_COSTO)


def cantidad(valor) -> float:
    return redondear(valor, DEC_CANTIDAD)
