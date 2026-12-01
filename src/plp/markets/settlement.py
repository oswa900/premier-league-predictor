"""Liquidación de apuestas con marcadores a 90 minutos más compensación.

Los cálculos usan líneas en cuartos de gol. Una línea de cuartos se divide en dos mitades: −0.25 equivale a 0 y −0.5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

OUTCOMES = ("home", "draw", "away")


class LineError(ValueError):
    """La opción o la línea no es válida."""


@dataclass(frozen=True)
class Settlement:
    """Fracciones ganada, devuelta y perdida de la apuesta. Siempre suman 1."""

    won: float
    returned: float
    lost: float

    def profit(self, odds: float) -> float:
        """Ganancia o pérdida por cada unidad apostada."""
        return self.won * (odds - 1) - self.lost


def halves(line: float) -> list[float]:
    quarters = line * 4
    if quarters != round(quarters):
        raise LineError("La línea debe ser múltiplo de 0.25")
    # Las líneas terminadas en .25 o .75 se dividen en las dos más cercanas.
    return [line] if round(quarters) % 2 == 0 else [line - 0.25, line + 0.25]


def _settle(margins: list[float]) -> Settlement:
    """Una ventaja positiva gana, cero se devuelve y una negativa pierde."""
    n = len(margins)
    return Settlement(sum(m > 0 for m in margins) / n, sum(m == 0 for m in margins) / n,
                      sum(m < 0 for m in margins) / n)


def settle(market: str, selection: str, line: float | None, home: int, away: int) -> Settlement:
    """`line` es la línea de la opción elegida. En el hándicap visitante, es la del visitante."""
    if home < 0 or away < 0:
        raise LineError("El marcador no es válido")
    if market == "h2h" and selection in OUTCOMES and line is None:
        result = "home" if home > away else "draw" if home == away else "away"
        return _settle([1.0 if selection == result else -1.0])
    if line is not None and market == "totals" and selection in ("over", "under"):
        sign = 1 if selection == "over" else -1
        return _settle([sign * (home + away - x) for x in halves(line)])
    if line is not None and market == "spreads" and selection in ("home", "away"):
        difference = home - away if selection == "home" else away - home
        return _settle([difference + x for x in halves(line)])
    raise LineError("La opción o la línea no es válida para este mercado")


def expected(matrix: Any, market: str, selection: str, line: float | None) -> Settlement:
    """Liquidación esperada según una matriz de marcadores que suma 1."""
    m = np.asarray(matrix, dtype=float)
    if m.ndim != 2 or abs(m.sum() - 1) > 1e-9:
        raise LineError("La matriz debe sumar 1")
    total = np.zeros(3)
    for (h, a), p in np.ndenumerate(m):
        s = settle(market, selection, line, h, a)
        total += p * np.array([s.won, s.returned, s.lost])
    return Settlement(*(float(x) for x in total))


def fair_odds(s: Settlement) -> float | None:
    """Cuota con valor esperado igual a cero. No existe si la apuesta nunca puede ganar."""
    return 1 + s.lost / s.won if s.won > 0 else None


def safe_value(s: Settlement, odds: float, haircut: float) -> float:
    """Valor esperado con margen de seguridad. Sin devoluciones, equivale a probabilidad × cuota × margen − 1.

    El margen reduce el pago de la parte ganada, pero no las devoluciones.
    """
    return s.won * odds * haircut + s.returned - 1


def minimum_odds(s: Settlement, haircut: float, min_value: float) -> float | None:
    """Menor cuota que alcanza el valor mínimo con el margen de seguridad."""
    return (1 + min_value - s.returned) / (s.won * haircut) if s.won > 0 else None
