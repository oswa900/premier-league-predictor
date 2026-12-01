"""Modelo bayesiano jerárquico dinámico (protocolo, apartado "Modelo bayesiano").

El ataque y la defensa de cada equipo cambian como una caminata aleatoria. Cada día de partidos actualiza el estado con
una aproximación de Laplace: se busca la moda y la covarianza se calcula con la curvatura en ese punto.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Sequence

import numpy as np
from numpy.typing import NDArray

from plp.models.goals import FitError
from plp.models.reference import Played
from plp.models.scores import normalize, outcome_probabilities, poisson

Array = NDArray[np.float64]

PL, CH, HOME, PANDEMIC, GAP = range(5)
COMMON = 5


@dataclass(frozen=True)
class BayesSettings:
    yearly_sd: float
    initial_sd: float
    home_prior: tuple[float, float]
    pandemic_prior_sd: float
    gap_prior: tuple[float, float]
    quadrature_points: int
    max_goals: int
    pandemic: tuple[date, date]
    min_pandemic: int
    max_special_effect: float

    @classmethod
    def create(cls, protocol: Any, yearly_sd: float) -> "BayesSettings":
        b, g, d = protocol["bayes"], protocol["goals"], protocol["data"]
        return cls(
            yearly_sd, b["initial_sd"], tuple(g["home_prior"]), g["pandemic_prior_sd"],
            tuple(g["championship_gap_prior"]), b["quadrature_points"], g["max_goals"], protocol.pandemic,
            d["min_special_cases"], d["max_special_effect"],
        )


@dataclass(frozen=True)
class Prediction:
    matrix: Array
    mean: Array
    """Media de los logaritmos de los goles esperados."""
    covariance: Array


class BayesModel:
    """Estado actual. Los partidos deben llegar en orden, con todos los de un mismo día juntos."""

    def __init__(self, settings: BayesSettings) -> None:
        self.s = settings
        self.mean = np.array([0.0, 0.0, settings.home_prior[0], 0.0, settings.gap_prior[0]])
        self.cov = np.diag([
            1.0, 1.0, settings.home_prior[1] ** 2, settings.pandemic_prior_sd**2, settings.gap_prior[1] ** 2])
        self.teams: dict[str, int] = {}
        self.from_championship: list[bool] = []
        self.day: date | None = None
        self.pandemic_matches = 0

    def update_day(self, day: date, matches: Sequence[Played]) -> None:
        if self.day is not None and day <= self.day:
            raise ValueError("Los días deben estar en orden")
        if not matches or any(m.day != day for m in matches):
            raise ValueError("Todos los partidos deben ser del mismo día")
        self._advance(day)
        for m in matches:
            for team in (m.home, m.away):
                self._add(team, m.league == "CH")
        # La regla de 200 casos usa los partidos de días anteriores.
        special = self._in_pandemic(day) and self._pandemic_used()
        rows, goals = [], []
        for m in matches:
            rows += self._rows(m.home, m.away, CH if m.league == "CH" else PL, special)
            goals += [m.home_goals, m.away_goals]
        self._laplace(np.array(rows), np.array(goals, dtype=float))
        if self._in_pandemic(day):
            self.pandemic_matches += len(matches)

    def predict(self, home: str, away: str, day: date) -> Prediction:
        """Pronóstico de un partido de Premier. No modifica el estado."""
        if self.day is None or day <= self.day:
            raise ValueError("Solo se puede predecir después del último día usado")
        special = self._in_pandemic(day) and self._pandemic_used()
        result = self._predict(home, away, day, special)
        if special:
            general = self._predict(home, away, day, False)
            change = np.abs(
                outcome_probabilities(result.matrix[None]) - outcome_probabilities(general.matrix[None])).max()
            if change > self.s.max_special_effect:
                return general
        return result

    def strengths(self) -> tuple[list[str], Array, Array]:
        """Equipos, media y covarianza de sus ataques y defensas, sin la diferencia entre ligas."""
        names = sorted(self.teams)
        index = [self._attack(t) for t in names] + [self._attack(t) + 1 for t in names]
        return names, self.mean[index], self.cov[np.ix_(index, index)]

    # Partes internas

    def _in_pandemic(self, day: date) -> bool:
        return self.s.pandemic[0] <= day <= self.s.pandemic[1]

    def _pandemic_used(self) -> bool:
        return self.pandemic_matches >= self.s.min_pandemic

    def _attack(self, team: str) -> int:
        return COMMON + 2 * self.teams[team]

    def _drift(self, day: date) -> float:
        days = (day - self.day).days if self.day is not None else 0
        return self.s.yearly_sd**2 * days / 365

    def _advance(self, day: date) -> None:
        index = np.arange(COMMON, len(self.mean))
        self.cov[index, index] += self._drift(day)
        self.day = day

    def _add(self, team: str, championship: bool) -> None:
        if team in self.teams:
            return
        self.teams[team] = len(self.teams)
        self.from_championship.append(championship)
        n = len(self.mean)
        self.mean = np.concatenate([self.mean, np.zeros(2)])
        cov = np.zeros((n + 2, n + 2))
        cov[:n, :n] = self.cov
        cov[n, n] = cov[n + 1, n + 1] = self.s.initial_sd**2
        self.cov = cov

    def _rows(self, home: str, away: str, league: int, special: bool) -> list[Array]:
        h, a = np.zeros(len(self.mean)), np.zeros(len(self.mean))
        h[league] = a[league] = 1
        h[HOME] = 1
        h[PANDEMIC] = float(special)
        for row, attack, defense in ((h, home, away), (a, away, home)):
            # Un equipo nuevo que se predice en Premier viene de Championship.
            for team, sign, offset in ((attack, 1.0, 0), (defense, -1.0, 1)):
                if team in self.teams:
                    row[self._attack(team) + offset] += sign
                    came_up = self.from_championship[self.teams[team]]
                else:
                    came_up = True
                row[GAP] -= sign * came_up
        return [h, a]

    def _laplace(self, x: Array, y: Array) -> None:
        """Moda de la distribución posterior, calculada en el espacio de los partidos del día."""
        prior, px = self.mean, self.cov @ x.T
        base = x @ prior
        gram = x @ px

        # La moda tiene la forma prior + px · z, así que solo hay que buscar z.
        def objective(z: Array) -> float:
            eta = base + gram @ z
            with np.errstate(over="ignore"):
                return float((y * eta - np.exp(eta)).sum() - 0.5 * z @ gram @ z)

        z = np.zeros(len(y))
        value = objective(z)
        for _ in range(100):
            eta = base + gram @ z
            rate = np.exp(eta)
            # En la moda, z = y − exp(eta).
            residual = y - rate - z
            step = np.linalg.solve(np.eye(len(y)) + rate[:, None] * gram, residual)
            if np.abs(gram @ step).max() < 1e-10 and np.abs(step).max() < 1e-8:
                break
            scale = 1.0
            while True:
                new = objective(z + scale * step)
                if np.isfinite(new) and new >= value - 1e-10 * max(1.0, abs(value)):
                    break
                scale /= 2
                if scale < 1e-8:
                    raise FitError("La actualización bayesiana no mejora")
            z = z + scale * step
            value = new
        else:
            raise FitError("La actualización bayesiana no convergió")
        rate = np.exp(base + gram @ z)
        self.mean = prior + px @ z
        innovation = gram + np.diag(1 / rate)
        self.cov = self.cov - px @ np.linalg.solve(innovation, px.T)
        self.cov = (self.cov + self.cov.T) / 2

    def _predict(self, home: str, away: str, day: date, special: bool) -> Prediction:
        x = np.array(self._rows(home, away, PL, special))
        mean, cov = x @ self.mean, x @ self.cov @ x.T
        drift = self._drift(day)
        # Cada tasa depende de un ataque y una defensa distintos. Además, cambian hasta el día del partido.
        for team in (home, away):
            extra = drift if team in self.teams else self.s.initial_sd**2
            cov = cov + extra * np.eye(2)
        nodes, weights = np.polynomial.hermite.hermgauss(self.s.quadrature_points)
        z = np.sqrt(2) * np.stack([g.ravel() for g in np.meshgrid(nodes, nodes, indexing="ij")], axis=1)
        w = np.outer(weights, weights).ravel() / np.pi
        rates = np.exp(mean + z @ np.linalg.cholesky(cov).T)
        home_goals, away_goals = poisson(rates[:, 0], self.s.max_goals), poisson(rates[:, 1], self.s.max_goals)
        matrix = np.einsum("k,ki,kj->ij", w, home_goals, away_goals)
        return Prediction(normalize(matrix), mean, cov)


def group_days(matches: Iterable[Played]) -> list[tuple[date, list[Played]]]:
    days: dict[date, list[Played]] = {}
    for m in sorted(matches, key=lambda m: (m.day, m.league, m.home, m.away)):
        days.setdefault(m.day, []).append(m)
    return list(days.items())
