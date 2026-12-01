"""Métodos para quitar el margen de las cuotas.

El protocolo usa el método de potencia. Los métodos proporcional y de Shin son análisis de sensibilidad.
"""

from __future__ import annotations

import math
from typing import Callable, Sequence

from scipy.optimize import brentq


class OddsError(ValueError):
    """Las cuotas no son válidas."""


def implied(odds: Sequence[float]) -> list[float]:
    if len(odds) < 2 or any(not math.isfinite(o) or o <= 1 for o in odds):
        raise OddsError("Cada cuota debe ser mayor que 1")
    return [1 / o for o in odds]


def booksum(odds: Sequence[float]) -> float:
    """Suma de las probabilidades implícitas. Lo que pasa de 1 es el margen de la casa."""
    return sum(implied(odds))


def proportional(odds: Sequence[float]) -> list[float]:
    q = implied(odds)
    return [x / sum(q) for x in q]


def power(odds: Sequence[float]) -> list[float]:
    """Busca el exponente que hace que las probabilidades sumen 1. También sirve si suman menos de 1."""
    q = implied(odds)

    def excess(k: float) -> float:
        return sum(x**k for x in q) - 1

    # Con un exponente cercano a 0 la suma es mayor que 1; con uno muy grande, es menor.
    high = 1.0
    while excess(high) > 0:
        high *= 2
        if high > 1e6:
            raise OddsError("No se pudo quitar el margen")
    k = brentq(excess, 1e-9, high, xtol=1e-14, rtol=1e-14)
    p = [x**k for x in q]
    # Quita el pequeño error que deja la búsqueda.
    return [x / sum(p) for x in p]


def shin(odds: Sequence[float]) -> list[float]:
    """Método de Shin. Solo se puede usar si las probabilidades implícitas suman 1 o más."""
    q = implied(odds)
    total = sum(q)
    if total < 1 - 1e-12:
        raise OddsError("El método de Shin necesita que la casa tenga margen")
    if total <= 1 + 1e-12:
        return [x / total for x in q]

    def probabilities(z: float) -> list[float]:
        return [(math.sqrt(z * z + 4 * (1 - z) * x * x / total) - z) / (2 * (1 - z)) for x in q]

    def excess(z: float) -> float:
        return sum(probabilities(z)) - 1

    high = 1 - 1e-9
    if excess(high) > 0:
        raise OddsError("No se pudo quitar el margen")
    p = probabilities(brentq(excess, 0.0, high, xtol=1e-15, rtol=1e-14))
    return [x / sum(p) for x in p]


METHODS: dict[str, Callable[[Sequence[float]], list[float]]] = {
    "power": power, "proportional": proportional, "shin": shin,
}
