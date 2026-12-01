"""Requisito previo del modelo bayesiano: recuperar valores conocidos en simulaciones (protocolo)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np

from plp.models.bayes import BayesModel, BayesSettings, group_days
from plp.models.goals import FitError


@dataclass(frozen=True)
class SimulatedMatch:
    league: str
    day: date
    home: str
    away: str
    home_goals: int
    away_goals: int


def round_robin(n: int) -> list[list[tuple[int, int]]]:
    """Jornadas de ida y vuelta. Cada equipo juega una vez por jornada."""
    order = list(range(n))
    first = []
    for r in range(n - 1):
        games = [(order[k], order[-1 - k]) for k in range(n // 2)]
        first.append([(a, h) if (r + k) % 2 else (h, a) for k, (h, a) in enumerate(games)])
        order = [order[0], order[-1], *order[1:-1]]
    return first + [[(a, h) for h, a in games] for games in first]


def check_bayes(protocol: Any) -> dict[str, Any]:
    rules = protocol["bayes"]["simulation"]
    settings = BayesSettings.create(protocol, rules["yearly_sd"])
    rng = np.random.default_rng(protocol.seed)
    correlations: list[float] = []
    inside: list[bool] = []
    n = rules["teams"]
    names = [f"t{i:02d}" for i in range(n)]
    try:
        for _ in range(rules["repetitions"]):
            # Primera columna: ataque. Segunda: defensa.
            true = rng.normal(0, protocol["bayes"]["initial_sd"], size=(n, 2))
            previous: date | None = None
            matches: list[SimulatedMatch] = []
            for season in range(rules["seasons"]):
                for week, games in enumerate(round_robin(n)):
                    # Estas fechas son anteriores a la pandemia.
                    day = date(2010 + season, 8, 14) + timedelta(days=7 * week)
                    if previous is not None:
                        days = (day - previous).days
                        true = true + rng.normal(0, rules["yearly_sd"] * np.sqrt(days / 365), size=(n, 2))
                    previous = day
                    for h, a in games:
                        rates = np.exp([rules["league"] + rules["home"] + true[h, 0] - true[a, 1],
                                        rules["league"] + true[a, 0] - true[h, 1]])
                        goals = rng.poisson(rates)
                        matches.append(SimulatedMatch("PL", day, names[h], names[a], int(goals[0]), int(goals[1])))
            model = BayesModel(settings)
            for day, group in group_days(matches):
                model.update_day(day, group)
            order, mean, cov = model.strengths()
            if order != names:
                raise AssertionError("El orden de los equipos no es el esperado")
            center = np.eye(n) - 1 / n
            for k in range(2):
                part = slice(k * n, (k + 1) * n)
                estimate = center @ mean[part]
                expected = center @ true[:, k]
                sd = np.sqrt(np.diag(center @ cov[part, part] @ center))
                correlations.append(float(np.corrcoef(estimate, expected)[0, 1]))
                inside += list(np.abs(estimate - expected) <= 1.6448536269514722 * sd)
    except FitError as e:
        return {"passed": False, "reason": str(e)}
    correlation, coverage = float(np.mean(correlations)), float(np.mean(inside))
    low, high = rules["coverage_90"]
    return {
        "passed": bool(correlation >= rules["min_correlation"] and low <= coverage <= high),
        "mean_correlation": correlation, "min_correlation_seen": min(correlations),
        "coverage_90": coverage, "values": len(inside),
        "required": {"correlation": rules["min_correlation"], "coverage": [low, high]},
    }
