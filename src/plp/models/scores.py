"""Matrices de marcadores. Todos los mercados salen de una misma matriz, así que siempre son coherentes.

La forma es (partidos, goles del local, goles del visitante).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.special import gammaln

Array = NDArray[np.float64]
Mask = NDArray[np.bool_]


def poisson(rate: Array, max_goals: int) -> Array:
    """Probabilidad de 0 a `max_goals` goles. Agrega una dimensión al final."""
    r = np.asarray(rate, dtype=float)[..., None]
    if np.any(r <= 0) or not np.all(np.isfinite(r)):
        raise ValueError("Los goles esperados deben ser positivos")
    goals = np.arange(max_goals + 1)
    return np.exp(goals * np.log(r) - r - gammaln(goals + 1))


def normalize(matrix: Array) -> Array:
    return matrix / matrix.sum(axis=(-2, -1), keepdims=True)


def dixon_coles_factors(home: Array, away: Array, rho: float) -> Array:
    """Corrección de 0-0, 0-1, 1-0 y 1-1, en ese orden."""
    return np.stack([
        1 - home * away * rho, 1 + home * rho, 1 + away * rho, np.full(np.shape(home), 1 - rho, dtype=float),
    ], axis=-1)


def score_matrix(home: Array, away: Array, max_goals: int, rho: float = 0.0) -> Array:
    h, a = np.atleast_1d(np.asarray(home, dtype=float)), np.atleast_1d(np.asarray(away, dtype=float))
    matrix = poisson(h, max_goals)[:, :, None] * poisson(a, max_goals)[:, None, :]
    if rho != 0:
        factors = dixon_coles_factors(h, a, rho)
        if np.any(factors <= 0):
            raise ValueError("La corrección de Dixon-Coles no es válida para estos goles")
        matrix[:, 0, 0] *= factors[:, 0]
        matrix[:, 0, 1] *= factors[:, 1]
        matrix[:, 1, 0] *= factors[:, 2]
        matrix[:, 1, 1] *= factors[:, 3]
    return normalize(matrix)


@dataclass(frozen=True)
class Grid:
    """Datos de cada celda, para saber a qué opción de cada mercado corresponde."""

    difference: NDArray[np.int64]
    total: NDArray[np.int64]
    both: Mask

    @classmethod
    def of(cls, size: int) -> "Grid":
        h, a = np.indices((size, size))
        return cls(h - a, h + a, (h > 0) & (a > 0))


def _sum(matrix: Array, mask: Mask) -> Array:
    return matrix[:, mask].sum(axis=1)


def outcome_probabilities(matrix: Array) -> Array:
    """Local, empate y visitante."""
    g = Grid.of(matrix.shape[1])
    return np.stack([_sum(matrix, g.difference > 0), _sum(matrix, g.difference == 0),
                     _sum(matrix, g.difference < 0)], axis=1)


def over_probability(matrix: Array, line: float) -> Array:
    """Probabilidad de superar una línea de goles de media unidad."""
    if line % 1 != 0.5:
        raise ValueError("Esta línea puede devolver la apuesta")
    return _sum(matrix, Grid.of(matrix.shape[1]).total > line)


def both_score_probability(matrix: Array) -> Array:
    return _sum(matrix, Grid.of(matrix.shape[1]).both)


def handicap_probability(matrix: Array, line: float) -> Array:
    """Probabilidad de que el local gane con un hándicap de media unidad."""
    if abs(line) % 1 != 0.5:
        raise ValueError("Esta línea puede devolver la apuesta")
    return _sum(matrix, Grid.of(matrix.shape[1]).difference + line > 0)


def adjust(
    matrix: Array, outcomes: Array, over25: Array, *, tolerance: float = 1e-11, iterations: int = 2000
) -> tuple[Array, Mask]:
    """Ajusta cada matriz al 1X2 y a más/menos de 2.5 con el menor cambio posible (ajuste proporcional iterativo).

    Devuelve las matrices e indica cuáles convergieron. Las demás quedan sin cambios.
    """
    g = Grid.of(matrix.shape[1])
    sides = (g.difference > 0, g.difference == 0, g.difference < 0)
    goals = (g.total > 2.5, g.total < 2.5)
    # Ambos mercados dividen la matriz en 6 zonas. Dentro de cada una, las proporciones no cambian.
    start = np.stack([np.stack([_sum(matrix, s & t) for t in goals], axis=1) for s in sides], axis=1)
    goal_target = np.stack([over25, 1 - over25], axis=1)
    valid = (
        np.all(np.isfinite(outcomes) & (outcomes > 0), axis=1)
        & np.all(np.isfinite(goal_target) & (goal_target > 0), axis=1)
        & (np.abs(outcomes.sum(axis=1) - 1) < 1e-9)
        & np.all(start > 0, axis=(1, 2))
    )
    cells = start.copy()
    converged = np.zeros(len(matrix), dtype=bool)
    pending = np.flatnonzero(valid)
    for _ in range(iterations):
        if len(pending) == 0:
            break
        c = cells[pending]
        c *= (outcomes[pending] / c.sum(axis=2))[:, :, None]
        c *= (goal_target[pending] / c.sum(axis=1))[:, None, :]
        cells[pending] = c
        done = np.abs(c.sum(axis=2) - outcomes[pending]).max(axis=1) < tolerance
        converged[pending[done]] = True
        pending = pending[~done]

    factor = np.ones_like(start)
    factor[converged] = cells[converged] / start[converged]
    out = matrix.copy()
    for i, side in enumerate(sides):
        for j, goal in enumerate(goals):
            out[:, side & goal] *= factor[:, i, j][:, None]
    out[converged] = normalize(out[converged])
    return out, converged
