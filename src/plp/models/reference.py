"""Referencias sencillas: frecuencia histórica y Elo.

Los valores de Elo son fijos y se eligieron sin ajustarlos a los resultados. Solo sirven para el flujo piloto. El
protocolo de la fase 3 definirá qué configuraciones se comparan.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Protocol


class Played(Protocol):
    """Datos mínimos de un partido terminado."""

    @property
    def league(self) -> str: ...
    @property
    def day(self) -> date: ...
    @property
    def home(self) -> str: ...
    @property
    def away(self) -> str: ...
    @property
    def home_goals(self) -> int: ...
    @property
    def away_goals(self) -> int: ...


Probabilities = tuple[float, float, float]
"""Local, empate y visitante."""


def outcome(home_goals: int, away_goals: int) -> int:
    return 0 if home_goals > away_goals else 1 if home_goals == away_goals else 2


def until(matches: Iterable[Played], cutoff: date) -> list[Played]:
    """Partidos hasta `cutoff`, incluido, en un orden que no depende de la entrada."""
    return sorted((m for m in matches if m.day <= cutoff), key=lambda m: (m.day, m.league, m.home, m.away))


def frequency(matches: Iterable[Played], cutoff: date) -> Probabilities:
    """Frecuencia de cada resultado en la Premier hasta la fecha límite."""
    counts = Counter(outcome(m.home_goals, m.away_goals) for m in until(matches, cutoff) if m.league == "PL")
    total = sum(counts.values())
    if total == 0:
        raise ValueError("No hay partidos de Premier antes de la fecha límite")
    # Se suma 1 a cada resultado para que ninguna probabilidad sea 0.
    return tuple((counts[i] + 1) / (total + 3) for i in range(3))  # type: ignore[return-value]


@dataclass(frozen=True)
class EloParams:
    k: float = 20.0
    home: float = 65.0
    draw: float = 0.68
    start_pl: float = 1500.0
    start_ch: float = 1350.0

    def __post_init__(self) -> None:
        if self.k <= 0 or self.draw <= 0:
            raise ValueError("Parámetros de Elo no válidos")


def elo_ratings(
    matches: Iterable[Played], cutoff: date, params: EloParams = EloParams(),
    initial: dict[str, float] | None = None,
) -> dict[str, float]:
    """Fuerza de cada equipo después de los partidos hasta la fecha límite.

    `initial` permite continuar desde un estado anterior. En ese caso, todos los partidos deben ser posteriores a él.
    """
    ratings = dict(initial or {})
    start = {"PL": params.start_pl, "CH": params.start_ch}
    batch: list[Played] = []

    def apply() -> None:
        # Los partidos del mismo día usan la fuerza que tenían antes de ese día.
        changes: dict[str, float] = {}
        for m in batch:
            for team in (m.home, m.away):
                ratings.setdefault(team, start[m.league])
            expected = 1 / (1 + 10 ** (-(ratings[m.home] + params.home - ratings[m.away]) / 400))
            actual = 1 - outcome(m.home_goals, m.away_goals) / 2
            change = params.k * (actual - expected)
            changes[m.home] = changes.get(m.home, 0.0) + change
            changes[m.away] = changes.get(m.away, 0.0) - change
        for team, change in changes.items():
            ratings[team] += change
        batch.clear()

    for m in until(matches, cutoff):
        if batch and batch[-1].day != m.day:
            apply()
        batch.append(m)
    apply()
    return ratings


def elo_probabilities(difference: float, draw: float) -> Probabilities:
    """Modelo de Davidson. `difference` es la fuerza del local, con localía, menos la del visitante."""
    # Con un límite, una diferencia extrema no produce una probabilidad de 0.
    g = math.exp(max(-12.0, min(12.0, difference * math.log(10) / 800)))
    total = g + 1 / g + draw
    return g / total, draw / total, 1 / g / total
