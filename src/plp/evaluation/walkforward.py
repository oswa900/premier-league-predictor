"""Pronósticos en orden cronológico de todas las configuraciones.

Cada partido usa datos hasta D−2. Los clasificadores se entrenan solo con temporadas anteriores. Los cálculos se reparten
entre procesos, con un hilo cada uno, y el resultado no depende de cuántos se usen.
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Sequence

import numpy as np
from numpy.typing import NDArray
from threadpoolctl import threadpool_limits

from plp.data.managers import Appointment
from plp.data.reconcile import Match
from plp.evaluation.metrics import apply_temperature, fit_temperature
from plp.evaluation.protocol import Protocol
from plp.models.bayes import BayesModel, BayesSettings, group_days
from plp.models.classifiers import Trained, make_factory, train
from plp.models.features import FeatureBuilder, Fixture, elo_by_cutoff, elo_difference
from plp.models.goals import FitError, GoalSettings, MatchTable, fit_goals
from plp.models.reference import EloParams, outcome
from plp.models.scores import adjust, outcome_probabilities, over_probability
from plp.sources.parsers import decision_cutoff

Array = NDArray[np.float64]
Labels = NDArray[np.int64]

CLASSIFIERS = ("elo", "logistic", "naive_bayes", "boosting")


@dataclass(frozen=True)
class Data:
    """Partidos de Premier que se predicen o se usan para entrenar clasificadores, en orden cronológico."""

    matches: list[Match]
    appointments: list[Appointment]
    fixtures: list[Fixture]
    goals: NDArray[np.int64]
    y: Labels
    season: NDArray[np.int64]
    day: NDArray[np.int64]
    premier: dict[int, set[str]]

    @classmethod
    def create(cls, protocol: Protocol, matches: list[Match], appointments: list[Appointment]) -> "Data":
        premier: dict[int, set[str]] = {}
        for m in matches:
            if m.league == "PL":
                premier.setdefault(int(m.season[:4]), set()).update((m.home, m.away))
        first = protocol["data"]["first_classifier_season"]
        used = sorted((m for m in matches if m.league == "PL" and int(m.season[:4]) >= first),
                      key=lambda m: (m.day, m.home))
        return cls(
            matches, appointments, [Fixture(int(m.season[:4]), m.day, m.home, m.away) for m in used],
            np.array([(m.home_goals, m.away_goals) for m in used], dtype=np.int64),
            np.array([outcome(m.home_goals, m.away_goals) for m in used], dtype=np.int64),
            np.array([int(m.season[:4]) for m in used], dtype=np.int64),
            np.array([m.day.toordinal() for m in used], dtype=np.int64), premier,
        )

    def rows(self, seasons: Sequence[int]) -> NDArray[np.int64]:
        return np.flatnonzero(np.isin(self.season, list(seasons)))


@dataclass
class Raw:
    """Pronósticos sin calibrar. Las filas coinciden con `Data.fixtures`; las que no se predicen son NaN."""

    outcomes: Array
    matrix: Array


@dataclass
class Predictions:
    raw: dict[str, Raw] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    removed: dict[str, dict[int, list[str]]] = field(default_factory=dict)


# Procesos

_STATE: dict[str, Any] = {}


def _start(protocol: Protocol, data: Data) -> None:
    _STATE.update(protocol=protocol, data=data)
    _STATE["limits"] = threadpool_limits(1)


def _features(season: int) -> tuple[Array, Array]:
    protocol, data = _STATE["protocol"], _STATE["data"]
    if "builder" not in _STATE:
        _STATE["builder"] = FeatureBuilder(protocol, data.matches, data.premier, data.appointments)
    return _STATE["builder"].build([data.fixtures[i] for i in data.rows([season])])


def _goals(task: tuple[dict[str, Any], int]) -> Array | str:
    configuration, season = task
    protocol, data = _STATE["protocol"], _STATE["data"]
    if "table" not in _STATE:
        _STATE["table"] = MatchTable(data.matches, protocol.pandemic)
    s = GoalSettings.create(
        protocol, configuration["half_life"], configuration["team_sd"], configuration["family"] == "dixon_coles")
    rows = data.rows([season])
    out = np.empty((len(rows), s.max_goals + 1, s.max_goals + 1))
    fits: dict[date, Any] = {}
    try:
        for k, i in enumerate(rows):
            f = data.fixtures[i]
            cutoff = decision_cutoff(f.day)
            if cutoff not in fits:
                fits[cutoff] = fit_goals(_STATE["table"], cutoff, s)
            out[k] = fits[cutoff].predict(f.home, f.away, f.day)[0]
    except FitError as e:
        return str(e)
    return out


def _bayes(task: tuple[dict[str, Any], list[int]]) -> Array | str:
    configuration, seasons = task
    protocol, data = _STATE["protocol"], _STATE["data"]
    s = BayesSettings.create(protocol, configuration["yearly_sd"])
    model = BayesModel(s)
    days = group_days(data.matches)
    position = 0
    rows = data.rows(seasons)
    out = np.empty((len(rows), s.max_goals + 1, s.max_goals + 1))
    try:
        for k, i in enumerate(rows):
            f = data.fixtures[i]
            cutoff = decision_cutoff(f.day)
            while position < len(days) and days[position][0] <= cutoff:
                model.update_day(*days[position])
                position += 1
            out[k] = model.predict(f.home, f.away, f.day).matrix
    except FitError as e:
        return str(e)
    return out


# Modelos que se calculan en el proceso principal

def elo_feature(protocol: Protocol, data: Data, k: float) -> Array:
    e = protocol["elo"]
    params = EloParams(k=k, home=e["home"], start_pl=e["start_pl"], start_ch=e["start_ch"])
    cutoffs = [decision_cutoff(f.day) for f in data.fixtures]
    ratings = elo_by_cutoff(data.matches, sorted(set(cutoffs)), params)
    return np.array([
        elo_difference(ratings[c], f.home, f.away, params) for c, f in zip(cutoffs, data.fixtures)])


def running_frequency(data: Data, rows: NDArray[np.int64], events: Callable[[Match], Sequence[bool]]) -> Array:
    """Frecuencia de cada suceso hasta D−2, con un caso agregado al sí y otro al no."""
    played = sorted((m for m in data.matches if m.league == "PL"), key=lambda m: (m.day, m.home))
    days = np.array([m.day.toordinal() for m in played])
    total = np.cumsum(np.array([events(m) for m in played], dtype=float), axis=0)
    cutoffs = np.array([decision_cutoff(data.fixtures[i].day).toordinal() for i in rows])
    n = np.searchsorted(days, cutoffs, side="right")
    if np.any(n == 0):
        raise ValueError("No hay partidos antes de la fecha límite")
    return (total[n - 1] + 1) / (n[:, None] + 2)


def outcome_frequency(data: Data, rows: NDArray[np.int64]) -> Array:
    """Frecuencia de local, empate y visitante, con un caso agregado a cada uno."""
    def events(m: Match) -> list[bool]:
        return [outcome(m.home_goals, m.away_goals) == k for k in range(3)]

    # running_frequency usa (casos + 1) / (n + 2). Al normalizar, queda (casos + 1) / (n + 3).
    p = running_frequency(data, rows, events)
    return p / p.sum(axis=1, keepdims=True)


def classify(
    protocol: Protocol, data: Data, configuration: dict[str, Any], x: Array, names: list[str], seasons: Sequence[int]
) -> tuple[Array, dict[int, list[str]]]:
    """Entrena antes de cada temporada y predice todos sus partidos."""
    d, special = protocol["data"], protocol["features"]["special"]
    factory = make_factory(protocol, configuration)
    out = np.full((len(data.y), 3), np.nan)
    removed: dict[int, list[str]] = {}
    for season in seasons:
        past, now = np.flatnonzero(data.season < season), data.rows([season])
        model: Trained = train(
            factory, x[past], data.y[past], names, special,
            min_cases=d["min_special_cases"], max_effect=d["max_special_effect"])
        out[now] = model.predict(x[now])
        if model.removed:
            removed[int(season)] = list(model.removed)
    return out, removed


def predict_all(
    protocol: Protocol, data: Data, seasons: Sequence[int], *, configurations: list[dict[str, Any]] | None = None,
    skip: dict[str, str] | None = None, workers: int | None = None, log: Callable[[str], None] = print,
) -> Predictions:
    """Calcula las configuraciones pedidas. `skip` indica las que no pueden competir y por qué."""
    chosen = protocol.configurations if configurations is None else configurations
    result = Predictions(failures=dict(skip or {}))
    active = [c for c in chosen if c["id"] not in result.failures]
    seasons = list(seasons)
    size = protocol["goals"]["max_goals"] + 1
    n = len(data.y)
    rows = data.rows(seasons)
    every = sorted(set(data.season.tolist()))
    # Cada proceso nuevo lee estas variables antes de cargar NumPy.
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[name] = "1"
    workers = workers or max(1, min(10, (os.cpu_count() or 2) - 2))

    with threadpool_limits(1), ProcessPoolExecutor(workers, initializer=_start, initargs=(protocol, data)) as pool:
        # Las variables y el Dixon-Coles fijo también cubren las temporadas de entrenamiento.
        feature_jobs = {s: pool.submit(_features, s) for s in every}
        goal_jobs = {
            (c["id"], s): pool.submit(_goals, (c, s))
            for c in active if c["family"] in ("poisson", "dixon_coles") for s in seasons}
        bayes_jobs = {c["id"]: pool.submit(_bayes, (c, seasons)) for c in active if c["family"] == "bayes"}

        groups: dict[str, list[str]] = protocol["features"]["groups"]
        names = [name for group in groups.values() for name in group]
        features = np.full((n, len(names)), np.nan)
        base = np.full((n, size, size), np.nan)
        for s, job in feature_jobs.items():
            features[data.rows([s])], base[data.rows([s])] = job.result()
        log("Variables y Dixon-Coles fijo: listos")

        for c in active:
            family, key = c["family"], c["id"]
            if family in ("poisson", "dixon_coles", "bayes"):
                matrix = np.full((n, size, size), np.nan)
                parts = ([(rows, bayes_jobs[key].result())] if family == "bayes"
                         else [(data.rows([s]), goal_jobs[key, s].result()) for s in seasons])
                errors = [part for _, part in parts if isinstance(part, str)]
                if errors:
                    result.failures[key] = errors[0]
                    log(f"{key}: FALLÓ. {errors[0]}")
                    continue
                for where, part in parts:
                    matrix[where] = part
                p = np.full((n, 3), np.nan)
                p[rows] = outcome_probabilities(matrix[rows])
                result.raw[key] = Raw(p, matrix)
            elif family == "frequency":
                p = np.full((n, 3), np.nan)
                p[rows] = outcome_frequency(data, rows)
                result.raw[key] = Raw(p, base)
            elif family in CLASSIFIERS:
                if family == "elo":
                    x, used = elo_feature(protocol, data, c["k"])[:, None], ["elo_difference"]
                else:
                    used = [name for g in c["groups"] for name in groups[g]]
                    x = features[:, [names.index(name) for name in used]]
                p, removed = classify(protocol, data, c, x, used, seasons)
                result.raw[key] = Raw(p, base)
                if removed:
                    result.removed[key] = removed
            elif family != "ensemble":
                raise ValueError(f"Familia desconocida: {family}")
            log(f"{key}: listo" if family != "ensemble" else f"{key}: pendiente de sus miembros")

    for c in active:
        if c["family"] != "ensemble":
            continue
        missing = [m for m in c["members"] if m not in result.raw]
        if missing:
            result.failures[c["id"]] = f"Faltan miembros: {', '.join(missing)}"
            continue
        logs = np.mean([np.log(result.raw[m].outcomes) for m in c["members"]], axis=0)
        p = np.exp(logs)
        result.raw[c["id"]] = Raw(p / p.sum(axis=1, keepdims=True), base)
    return result


# Calibración

@dataclass(frozen=True)
class Calibrated:
    outcomes: Array
    matrix: Array
    temperatures: dict[int, tuple[float, float]]
    not_converged: int


def temperatures_from(
    protocol: Protocol, data: Data, raw: Raw, seasons: Sequence[int]
) -> tuple[float, float]:
    """Temperaturas de 1X2 y de más/menos de 2.5, ajustadas con esas temporadas."""
    rows = data.rows(seasons)
    low, high = protocol["evaluation"]["temperature_range"]
    over = over_probability(raw.matrix[rows], 2.5)
    under_result = (data.goals[rows].sum(axis=1) < 2.5).astype(np.int64)
    return (
        fit_temperature(raw.outcomes[rows], data.y[rows], (low, high)),
        fit_temperature(np.stack([over, 1 - over], axis=1), under_result, (low, high)),
    )


def apply_calibration(raw: Raw, rows: NDArray[np.int64], t: tuple[float, float]) -> tuple[Array, int]:
    """Matriz final de cada partido y cantidad de matrices que no convergieron."""
    over = over_probability(raw.matrix[rows], 2.5)
    goals = apply_temperature(np.stack([over, 1 - over], axis=1), t[1])[:, 0]
    matrix, converged = adjust(raw.matrix[rows], apply_temperature(raw.outcomes[rows], t[0]), goals)
    return matrix, int((~converged).sum())


def calibrate(protocol: Protocol, data: Data, raw: Raw, seasons: Sequence[int]) -> Calibrated:
    """Cada temporada usa las temperaturas de las tres anteriores."""
    before = protocol["evaluation"]["calibration_seasons"]
    outcomes = np.full_like(raw.outcomes, np.nan)
    matrix = np.full_like(raw.matrix, np.nan)
    temperatures: dict[int, tuple[float, float]] = {}
    failed = 0
    for season in seasons:
        t = temperatures_from(protocol, data, raw, range(season - before, season))
        rows = data.rows([season])
        matrix[rows], bad = apply_calibration(raw, rows, t)
        # Las métricas siempre usan la matriz final, aunque el ajuste no haya convergido.
        outcomes[rows] = outcome_probabilities(matrix[rows])
        temperatures[int(season)] = t
        failed += bad
    return Calibrated(outcomes, matrix, temperatures, failed)
