"""Poisson y Dixon-Coles con valores previos y pesos por antigüedad (protocolo, apartado "Goles").

Se ajusta desde cero en cada fecha límite. Así, el resultado no depende de los ajustes anteriores ni de cuántos procesos
se usen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Sequence

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize_scalar
from scipy.sparse import csr_matrix

from plp.models.reference import Played
from plp.models.scores import dixon_coles_factors, outcome_probabilities, score_matrix

Array = NDArray[np.float64]

# Posición de los valores comunes. Después van los ataques y las defensas.
PL, CH, HOME, PANDEMIC, GAP = range(5)
FIRST_TEAM = 5


class FitError(RuntimeError):
    """El ajuste no convergió."""


@dataclass(frozen=True)
class GoalSettings:
    half_life: float
    team_sd: float
    dixon_coles: bool
    window_half_lives: float
    home_prior: tuple[float, float]
    pandemic_prior_sd: float
    gap_prior: tuple[float, float]
    rho_range: tuple[float, float]
    max_goals: int
    pandemic: tuple[date, date]
    min_pandemic: int
    max_special_effect: float

    @classmethod
    def create(cls, protocol: Any, half_life: float, team_sd: float, dixon_coles: bool) -> "GoalSettings":
        g, d = protocol["goals"], protocol["data"]
        return cls(
            half_life, team_sd, dixon_coles, g["window_half_lives"], tuple(g["home_prior"]), g["pandemic_prior_sd"],
            tuple(g["championship_gap_prior"]), tuple(g["rho_range"]), g["max_goals"], protocol.pandemic,
            d["min_special_cases"], d["max_special_effect"],
        )


class MatchTable:
    """Partidos en columnas y ordenados por día, para ajustar rápido el modelo en muchas fechas."""

    def __init__(self, matches: Sequence[Played], pandemic: tuple[date, date]) -> None:
        ordered = sorted(matches, key=lambda m: (m.day, m.league, m.home, m.away))
        self.teams = {t: i for i, t in enumerate(sorted({t for m in ordered for t in (m.home, m.away)}))}
        self.names = list(self.teams)
        self.day = np.array([m.day.toordinal() for m in ordered], dtype=np.int64)
        self.home = np.array([self.teams[m.home] for m in ordered], dtype=np.int64)
        self.away = np.array([self.teams[m.away] for m in ordered], dtype=np.int64)
        self.goals = np.array([(m.home_goals, m.away_goals) for m in ordered], dtype=float).reshape(-1, 2)
        self.championship = np.array([m.league == "CH" for m in ordered], dtype=bool)
        first, last = (d.toordinal() for d in pandemic)
        self.pandemic = (self.day >= first) & (self.day <= last)

    def window(self, cutoff: date, days: float) -> slice:
        end = int(np.searchsorted(self.day, cutoff.toordinal(), side="right"))
        start = int(np.searchsorted(self.day, (cutoff - timedelta(days=days)).toordinal(), side="left"))
        return slice(start, end)


@dataclass(frozen=True)
class GoalFit:
    settings: GoalSettings
    # Solo incluye los equipos con partidos en la ventana.
    teams: dict[str, int]
    beta: Array
    share: Array
    rho: float
    pandemic_used: bool

    def rates(self, home: str, away: str, pandemic: bool) -> tuple[float, float]:
        """Goles esperados en un partido de Premier."""
        n = len(self.teams)

        def strength(team: str) -> tuple[float, float]:
            i = self.teams.get(team)
            if i is None:
                # Sin partidos en la ventana: equipo de Championship con ataque y defensa medios.
                return -self.beta[GAP], -self.beta[GAP]
            shift = self.beta[GAP] * self.share[i]
            return self.beta[FIRST_TEAM + i] - shift, self.beta[FIRST_TEAM + n + i] - shift

        (ha, hd), (aa, ad) = strength(home), strength(away)
        advantage = self.beta[HOME] + (self.beta[PANDEMIC] if pandemic and self.pandemic_used else 0.0)
        return float(np.exp(self.beta[PL] + advantage + ha - ad)), float(np.exp(self.beta[PL] + aa - hd))

    def predict(self, home: str, away: str, day: date) -> tuple[Array, tuple[float, float]]:
        """Matriz de marcadores y goles esperados."""
        first, last = self.settings.pandemic
        special = first <= day <= last and self.pandemic_used
        rates = self.rates(home, away, special)
        matrix = self._matrix(rates)
        if special:
            general = self.rates(home, away, False)
            other = self._matrix(general)
            change = np.abs(outcome_probabilities(matrix) - outcome_probabilities(other)).max()
            if change > self.settings.max_special_effect:
                return other[0], general
        return matrix[0], rates

    def _matrix(self, rates: tuple[float, float]) -> Array:
        h, a = np.array([rates[0]]), np.array([rates[1]])
        # rho es válido para los partidos anteriores. Si no lo es para este, se usa Poisson.
        rho = self.rho if np.all(dixon_coles_factors(h, a, self.rho) > 0) else 0.0
        return score_matrix(h, a, self.settings.max_goals, rho)


def fit_goals(table: MatchTable, cutoff: date, s: GoalSettings) -> GoalFit:
    rows = table.window(cutoff, s.half_life * s.window_half_lives)
    if rows.stop <= rows.start:
        raise FitError("No hay partidos en la ventana")
    weight = 0.5 ** ((cutoff.toordinal() - table.day[rows]) / s.half_life)
    present = np.unique(np.concatenate([table.home[rows], table.away[rows]]))
    position = np.full(len(table.teams), -1)
    position[present] = np.arange(len(present))
    home, away = position[table.home[rows]], position[table.away[rows]]
    n_teams, n = len(present), len(home)
    championship = table.championship[rows]

    total = np.bincount(home, weight, n_teams) + np.bincount(away, weight, n_teams)
    ch_weight = weight * championship
    share = (np.bincount(home, ch_weight, n_teams) + np.bincount(away, ch_weight, n_teams)) / total

    pandemic = table.pandemic[rows]
    pandemic_used = int(pandemic.sum()) >= s.min_pandemic
    league = np.where(championship, CH, PL)
    ones = np.ones(n)
    gap = share[away] - share[home]
    # Cada fila suma los valores que dan el logaritmo de los goles esperados de un equipo.
    local = [
        (league, ones), (np.full(n, HOME), ones), (np.full(n, PANDEMIC), (pandemic & pandemic_used).astype(float)),
        (np.full(n, GAP), gap), (FIRST_TEAM + home, ones), (FIRST_TEAM + n_teams + away, -ones),
    ]
    visitor = [
        (league, ones), (np.full(n, GAP), -gap), (FIRST_TEAM + away, ones), (FIRST_TEAM + n_teams + home, -ones),
    ]
    row_index = np.concatenate([np.arange(n)] * len(local) + [n + np.arange(n)] * len(visitor))
    columns = np.concatenate([c for c, _ in local + visitor])
    values = np.concatenate([v for _, v in local + visitor])
    size = FIRST_TEAM + 2 * n_teams
    x = csr_matrix((values, (row_index, columns)), shape=(2 * n, size))
    goals = np.concatenate([table.goals[rows, 0], table.goals[rows, 1]])

    mean = np.zeros(size)
    sd = np.full(size, float(s.team_sd))
    sd[[PL, CH]] = 1.0
    mean[HOME], sd[HOME] = s.home_prior
    sd[PANDEMIC] = s.pandemic_prior_sd
    mean[GAP], sd[GAP] = s.gap_prior
    beta = _newton(x, goals, np.concatenate([weight, weight]), mean, 1 / sd**2)

    rho = 0.0
    if s.dixon_coles:
        eta = np.asarray(x @ beta)
        rho = _fit_rho(np.exp(eta[:n]), np.exp(eta[n:]), table.goals[rows], weight, s.rho_range)
    teams = {table.names[int(i)]: k for k, i in enumerate(present)}
    return GoalFit(s, teams, beta, share, rho, pandemic_used)


def _newton(x: csr_matrix, y: Array, w: Array, mean: Array, precision: Array) -> Array:
    """Máximo de la verosimilitud con los valores previos. El problema es cóncavo, así que el máximo es único."""

    def objective(b: Array) -> float:
        eta = np.asarray(x @ b)
        # Un paso demasiado grande da un valor infinito. En ese caso, el paso se reduce.
        with np.errstate(over="ignore"):
            return float((w * (y * eta - np.exp(eta))).sum() - 0.5 * (precision * (b - mean) ** 2).sum())

    beta = mean.copy()
    value = objective(beta)
    for _ in range(100):
        mu = w * np.exp(np.asarray(x @ beta))
        gradient = np.asarray(x.T @ (w * y - mu)) - precision * (beta - mean)
        hessian = (x.T @ x.multiply(mu[:, None]).tocsr()).toarray() + np.diag(precision)
        step = np.linalg.solve(hessian, gradient)
        if np.abs(step).max() < 1e-10:
            return beta + step
        scale = 1.0
        while True:
            candidate = beta + scale * step
            new = objective(candidate)
            if np.isfinite(new) and new >= value - 1e-9 * abs(value):
                break
            scale /= 2
            if scale < 1e-8:
                raise FitError("El modelo de goles no mejora")
        beta, value = candidate, new
    raise FitError("El modelo de goles no convergió")


def _fit_rho(home: Array, away: Array, goals: Array, w: Array, limits: tuple[float, float]) -> float:
    low = (goals[:, 0] <= 1) & (goals[:, 1] <= 1)
    if not low.any():
        return 0.0
    cell = (2 * goals[low, 0] + goals[low, 1]).astype(int)
    rows = np.arange(len(cell))

    def loss(rho: float) -> float:
        factors = dixon_coles_factors(home, away, rho)
        # Las correcciones deben ser válidas en todos los partidos, no solo en los de pocos goles.
        if np.any(factors <= 0):
            return 1e12
        return -float((w[low] * np.log(factors[low][rows, cell])).sum())

    r = minimize_scalar(loss, bounds=limits, method="bounded", options={"xatol": 1e-8})
    if not r.success or r.fun >= 1e12:
        raise FitError("No se pudo ajustar Dixon-Coles")
    return float(r.x)
