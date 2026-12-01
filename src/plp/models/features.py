"""Variables de los clasificadores. Cada partido usa solo datos de D−2 o anteriores."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Sequence

import numpy as np
from numpy.typing import NDArray

from plp.data.managers import Appointment
from plp.models.goals import GoalSettings, MatchTable, fit_goals
from plp.models.reference import EloParams, Played, elo_ratings, outcome
from plp.sources.parsers import decision_cutoff

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Fixture:
    """Partido de Premier que se quiere predecir. No incluye el resultado."""

    season: int
    day: date
    home: str
    away: str


@dataclass(frozen=True)
class _Result:
    day: date
    at_home: bool
    points: int
    difference: int


class TeamHistory:
    """Resultados de cada equipo, ordenados por fecha."""

    def __init__(self, matches: Iterable[Played]) -> None:
        self._results: dict[str, list[_Result]] = defaultdict(list)
        for m in sorted(matches, key=lambda m: (m.day, m.league, m.home, m.away)):
            o = outcome(m.home_goals, m.away_goals)
            d = m.home_goals - m.away_goals
            self._results[m.home].append(_Result(m.day, True, (3, 1, 0)[o], d))
            self._results[m.away].append(_Result(m.day, False, (0, 1, 3)[o], -d))
        self._days = {t: [r.day for r in rs] for t, rs in self._results.items()}

    def until(self, team: str, cutoff: date) -> list[_Result]:
        return self._results[team][:bisect_right(self._days[team], cutoff)] if team in self._days else []


class FeatureBuilder:
    """Calcula las variables de cualquier partido. Guarda los ajustes de cada fecha límite para reutilizarlos."""

    def __init__(
        self, protocol: Any, matches: Sequence[Played], premier_teams: dict[int, set[str]],
        appointments: Sequence[Appointment],
    ) -> None:
        self._f = protocol["features"]
        self._elo = EloParams(
            k=protocol["elo"]["base_k"], home=protocol["elo"]["home"],
            start_pl=protocol["elo"]["start_pl"], start_ch=protocol["elo"]["start_ch"])
        base = protocol["goals"]["base"]
        self._settings = GoalSettings.create(protocol, base["half_life"], base["team_sd"], True)
        self._table = MatchTable(matches, protocol.pandemic)
        self._matches = matches
        self._history = TeamHistory(matches)
        self._premier = premier_teams
        self._appointments: dict[str, list[date]] = defaultdict(list)
        for a in sorted(appointments, key=lambda a: (a.day, a.team)):
            self._appointments[a.team].append(a.day)
        self.groups: dict[str, list[str]] = self._f["groups"]
        self.names = [n for group in self.groups.values() for n in group]

    def build(self, fixtures: Sequence[Fixture]) -> tuple[Array, Array]:
        """Devuelve las variables y las matrices del Dixon-Coles fijo, en el orden recibido."""
        size = self._settings.max_goals + 1
        rows, matrices = np.empty((len(fixtures), len(self.names))), np.empty((len(fixtures), size, size))
        by_cutoff: dict[date, list[int]] = defaultdict(list)
        for i, f in enumerate(fixtures):
            by_cutoff[decision_cutoff(f.day)].append(i)
        ratings = elo_by_cutoff(self._matches, sorted(by_cutoff), self._elo)
        for cutoff in sorted(by_cutoff):
            fit = fit_goals(self._table, cutoff, self._settings)
            for i in by_cutoff[cutoff]:
                f = fixtures[i]
                matrices[i], rates = fit.predict(f.home, f.away, f.day)
                values = self._values(f, cutoff)
                values["elo_difference"] = elo_difference(ratings[cutoff], f.home, f.away, self._elo)
                values["log_goals_home"], values["log_goals_away"] = np.log(rates)
                rows[i] = [values[n] for n in self.names]
        return rows, matrices

    def _values(self, f: Fixture, cutoff: date) -> dict[str, float]:
        out: dict[str, float] = {}
        for side, team in (("home", f.home), ("away", f.away)):
            results = self._history.until(team, cutoff)
            recent = results[-self._f["recent_matches"]:]
            out[f"{side}_points"] = self._shrink([r.points for r in recent])
            out[f"{side}_goal_difference"] = self._shrink([r.difference for r in recent])
            at_home = side == "home"
            venue = [r.difference for r in results if r.at_home == at_home][-self._f["recent_matches"]:]
            out[f"{side}_goal_difference_{'at_home' if at_home else 'away'}"] = self._shrink(venue)
            rest = (f.day - results[-1].day).days if results else self._f["max_rest_days"]
            out[f"{side}_rest"] = float(min(rest, self._f["max_rest_days"]))
            since = f.day - timedelta(days=14)
            out[f"{side}_matches_14_days"] = float(sum(r.day >= since for r in results))
            # Los participantes de cada temporada se conocen antes de que empiece.
            out[f"{side}_promoted"] = float(team not in self._premier[f.season - 1])
            named = self._appointments.get(team, [])
            last = named[: bisect_right(named, cutoff)][-1:]
            out[f"{side}_new_manager"] = float(
                bool(last) and (f.day - last[0]).days <= self._f["new_manager_days"])
        return out

    def _shrink(self, values: Sequence[float]) -> float:
        return sum(values) / (len(values) + self._f["shrinkage_matches"])


def elo_by_cutoff(
    matches: Sequence[Played], cutoffs: Sequence[date], params: EloParams
) -> dict[date, dict[str, float]]:
    """Da lo mismo que calcular `elo_ratings` para cada fecha, pero recorre los partidos una sola vez."""
    ordered = sorted(matches, key=lambda m: (m.day, m.league, m.home, m.away))
    out: dict[date, dict[str, float]] = {}
    ratings: dict[str, float] = {}
    position = 0
    for cutoff in sorted(cutoffs):
        end = position
        while end < len(ordered) and ordered[end].day <= cutoff:
            end += 1
        ratings = elo_ratings(ordered[position:end], cutoff, params, ratings)
        out[cutoff] = dict(ratings)
        position = end
    return out


def elo_difference(ratings: dict[str, float], home: str, away: str, params: EloParams) -> float:
    """Diferencia con localía. Un equipo sin partidos empieza con los puntos de Championship."""
    return ratings.get(home, params.start_ch) + params.home - ratings.get(away, params.start_ch)
