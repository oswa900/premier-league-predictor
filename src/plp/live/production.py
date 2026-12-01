"""Modelo en vivo: usa la configuración fijada antes de la prueba y solo actualiza sus datos.

La incertidumbre sale de repetir el ajuste con fechas completas remuestreadas. Mide cuánto cambia el modelo según los
partidos que se usan. No mide el azar de un partido ni otros errores posibles del modelo.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from numpy.typing import NDArray
from threadpoolctl import threadpool_limits

from plp.evaluation.walkforward import Raw, apply_calibration
from plp.fsio import canonical_json, read_json, sha256, write_json
from plp.markets.settlement import Settlement, fair_odds, minimum_odds, settle
from plp.models.goals import FIRST_TEAM, HOME, PL, GoalFit, GoalSettings, MatchTable, fit_goals
from plp.models.reference import Played, until
from plp.models.scores import outcome_probabilities, score_matrix
from plp.paths import PROJECT, Paths

Array = NDArray[np.float64]

FROZEN = PROJECT / "config" / "frozen.json"
PILOT = PROJECT / "config" / "pilot.json"
FAMILY = "poisson"

DOUBLE_CHANCE = {"home_draw": ("home", "draw"), "home_away": ("home", "away"), "draw_away": ("draw", "away")}
GOAL_LINES = (1.5, 2.5, 3.5)


class ModelError(RuntimeError):
    """El modelo no existe, no es válido o no pasó los controles."""


def pilot_rules() -> dict[str, Any]:
    rules = read_json(PILOT)
    if rules is None or rules["evaluable"] is not False:
        # Esta versión solo admite el piloto: no debe presentar sus pronósticos como evidencia.
        raise ModelError("La configuración del piloto no es válida")
    return rules


@dataclass(frozen=True)
class Model:
    """El primer ajuste da el pronóstico. Los demás solo se usan para la incertidumbre."""

    version: str
    configuration: str
    cutoff: date
    data_version: str
    temperatures: tuple[float, float]
    fits: tuple[GoalFit, ...]
    level: float


def _settings(protocol: Any, configuration: dict[str, Any]) -> GoalSettings:
    if configuration["family"] != FAMILY or configuration not in protocol.configurations:
        raise ModelError("El flujo en vivo no admite la configuración fijada")
    return GoalSettings.create(protocol, configuration["half_life"], configuration["team_sd"], False)


def resample_days(matches: Sequence[Played], rng: np.random.Generator) -> list[Played]:
    """Remuestrea fechas completas. Una fecha puede aparecer varias veces o ninguna."""
    days: dict[date, list[Played]] = defaultdict(list)
    for m in matches:
        days[m.day].append(m)
    order = sorted(days)
    chosen = np.sort(rng.integers(0, len(order), len(order)))
    return [m for i in chosen for m in days[order[int(i)]]]


def train(
    protocol: Any, frozen: dict[str, Any], rules: dict[str, Any], matches: Sequence[Played], cutoff: date,
    data_version: str,
) -> Model:
    selected = frozen["models"]["selected"]
    settings = _settings(protocol, selected["configuration"])
    used = until(matches, cutoff)
    # Los partidos fuera de la ventana no cambian el ajuste, así que no se remuestrean.
    first = cutoff.toordinal() - settings.half_life * settings.window_half_lives
    window = [m for m in used if m.day.toordinal() >= first]
    if not window:
        raise ModelError("No hay partidos para entrenar")
    rng = np.random.default_rng(protocol.seed)
    # Un solo hilo, como en la validación. Con más hilos, cambian los últimos decimales y la versión del modelo. Además,
    # en cálculos tan pequeños puede ser más lento.
    with threadpool_limits(1):
        fits = [fit_goals(MatchTable(window, protocol.pandemic), cutoff, settings)]
        for _ in range(rules["uncertainty_samples"]):
            fits.append(fit_goals(MatchTable(resample_days(window, rng), protocol.pandemic), cutoff, settings))
    t = selected["temperatures"]
    identity = {
        "frozen": sha256(canonical_json(frozen)), "rules": rules, "cutoff": cutoff.isoformat(), "data": data_version,
        "beta": [f.beta.tolist() for f in fits],
    }
    return Model(
        sha256(canonical_json(identity))[:16], selected["configuration"]["id"], cutoff, data_version,
        (t["outcome"], t["over_2.5"]), tuple(fits), rules["uncertainty_level"])


# Pronósticos

def _rates(fits: Sequence[GoalFit], home: str, away: str, day: date) -> Array:
    pandemic = fits[0].settings.pandemic
    if pandemic[0] <= day <= pandemic[1]:
        # El modelo en vivo solo se usa con partidos posteriores a la pandemia.
        raise ModelError("El modelo en vivo no predice partidos de la pandemia")
    return np.array([f.rates(home, away, False) for f in fits])


def calibrated(rates: Array, max_goals: int, temperatures: tuple[float, float]) -> Array:
    """Usa la misma calibración que la prueba."""
    matrix = score_matrix(rates[:, 0], rates[:, 1], max_goals)
    out, _ = apply_calibration(Raw(outcome_probabilities(matrix), matrix), np.arange(len(matrix)), temperatures)
    return out


@lru_cache(maxsize=256)
def _cells(size: int, market: str, selection: str, line: float | None) -> Array:
    """Fracción ganada, devuelta y perdida de cada marcador."""
    out = np.zeros((size, size, 3))
    for h in range(size):
        for a in range(size):
            if market == "double_chance":
                won = any(settle("h2h", s, None, h, a).won for s in DOUBLE_CHANCE[selection])
                s = Settlement(float(won), 0.0, float(not won))
            elif market == "both_score":
                won = (h > 0 and a > 0) == (selection == "yes")
                s = Settlement(float(won), 0.0, float(not won))
            else:
                s = settle(market, selection, line, h, a)
            out[h, a] = (s.won, s.returned, s.lost)
    # Se comparte entre consultas, así que no se puede modificar.
    out.setflags(write=False)
    return out


def default_options() -> list[tuple[str, str, float | None]]:
    return [
        *(("h2h", s, None) for s in ("home", "draw", "away")),
        *(("double_chance", s, None) for s in DOUBLE_CHANCE),
        *(("totals", s, x) for x in GOAL_LINES for s in ("over", "under")),
        *(("both_score", s, None) for s in ("yes", "no")),
        *(("spreads", s, x if s == "home" else -x) for x in (-0.5,) for s in ("home", "away")),
    ]


def option_key(market: str, selection: str, line: float | None) -> str:
    return market + ":" + selection + ("" if line is None else f":{line:+g}" if market == "spreads" else f":{line:g}")


def predict(
    model: Model, home: str, away: str, day: date, live: dict[str, Any], *,
    extra: Sequence[tuple[str, str, float | None]] = (),
) -> dict[str, Any]:
    """Todos los mercados salen de la misma matriz. `live` es el apartado en vivo del protocolo."""
    known = model.fits[0].teams
    if home == away or home not in known or away not in known:
        raise ModelError("Los equipos no son válidos o no tienen partidos recientes")
    if (day - model.cutoff).days < 2:
        raise ModelError("El modelo usa datos posteriores a la fecha permitida")
    size = model.fits[0].settings.max_goals + 1
    rates = _rates(model.fits, home, away, day)
    matrices = calibrated(rates, size - 1, model.temperatures)
    tail = (1 - model.level) / 2

    options = []
    for market, selection, line in dict.fromkeys([*default_options(), *extra]):
        values = np.tensordot(matrices, _cells(size, market, selection, line), axes=([1, 2], [0, 1]))
        s = Settlement(*(float(x) for x in values[0]))
        # Con devoluciones, se compara lo ganado con lo perdido. Sin devoluciones, es la probabilidad normal.
        chance = values[:, 0] / (values[:, 0] + values[:, 2])
        options.append({
            "key": option_key(market, selection, line), "market": market, "selection": selection, "line": line,
            "won": s.won, "returned": s.returned, "lost": s.lost, "probability": float(chance[0]),
            "low": float(np.quantile(chance[1:], tail)), "high": float(np.quantile(chance[1:], 1 - tail)),
            "fair_odds": fair_odds(s),
            "minimum_odds": minimum_odds(s, live["price_haircut"], live["min_expected_value"]),
        })
    outcomes = outcome_probabilities(matrices[:1])[0]
    shown = matrices[0][:6, :6]
    best = np.unravel_index(int(np.argmax(matrices[0])), matrices[0].shape)
    goals = np.arange(size)
    return {
        "model": model.configuration, "version": model.version, "cutoff": model.cutoff.isoformat(),
        "level": model.level, "outcomes": outcomes.tolist(),
        "expected_goals": [float((matrices[0].sum(axis=1) * goals).sum()),
                           float((matrices[0].sum(axis=0) * goals).sum())],
        "scores": shown.tolist(),
        "best_score": {"home": int(best[0]), "away": int(best[1]), "probability": float(matrices[0][best])},
        "options": options, "factors": _factors(model, home, away, day, float(outcomes[0])),
    }


def _factors(model: Model, home: str, away: str, day: date, probability: float) -> list[dict[str, Any]]:
    """Cuánto cambia la victoria local al quitar un dato del modelo. Son asociaciones, no causas."""
    fit = model.fits[0]
    size = fit.settings.max_goals

    def home_win(rates: tuple[float, float]) -> float:
        return float(outcome_probabilities(calibrated(np.array([rates]), size, model.temperatures))[0, 0])

    beta = fit.beta.copy()
    beta[HOME] = 0.0
    no_home = home_win(replace(fit, beta=beta).rates(home, away, False))
    # Dos equipos idénticos: quedan el nivel de goles y la localía.
    equal = home_win((float(np.exp(fit.beta[PL] + fit.beta[HOME])), float(np.exp(fit.beta[PL]))))
    return [
        {"id": "strength", "change": probability - equal},
        {"id": "home", "change": probability - no_home},
    ]


def strengths(model: Model, teams: Sequence[str]) -> dict[str, dict[str, float]]:
    """Ataque y defensa de cada equipo frente al promedio de los equipos indicados. Más es mejor en ambos."""
    fit = model.fits[0]
    n = len(fit.teams)
    raw = {}
    for t in teams:
        if t in fit.teams:
            i = fit.teams[t]
            shift = fit.beta[4] * fit.share[i]
            raw[t] = (fit.beta[FIRST_TEAM + i] - shift, fit.beta[FIRST_TEAM + n + i] - shift)
    if not raw:
        return {}
    mean = np.mean(list(raw.values()), axis=0)
    return {t: {"attack": float(a - mean[0]), "defense": float(d - mean[1])} for t, (a, d) in raw.items()}


# Versiones

def _to_json(model: Model, created: datetime) -> dict[str, Any]:
    return {
        "version": model.version, "configuration": model.configuration, "cutoff": model.cutoff.isoformat(),
        "data_version": model.data_version, "temperatures": list(model.temperatures), "level": model.level,
        "created_at": created.isoformat(),
        "fits": [{"teams": list(f.teams), "beta": f.beta.tolist(), "share": f.share.tolist(),
                  "pandemic_used": f.pandemic_used} for f in model.fits],
    }


def load_version(folder: Path, protocol: Any, version: str) -> Model:
    try:
        record = read_json(folder / f"{version}.json")
    except ValueError:
        # El archivo no es JSON válido o no usa UTF-8.
        record = {}
    if record is None:
        raise ModelError(f"Falta el modelo {version}")
    body = {k: v for k, v in record.items() if k != "sha256"} if isinstance(record, dict) else {}
    # La huella demuestra que el resto del archivo es exactamente el que se guardó.
    if body.get("version") != version or record.get("sha256") != sha256(canonical_json(body)):
        raise ModelError(f"El modelo {version} cambió después de guardarse")
    configuration = next((c for c in protocol.configurations if c["id"] == record["configuration"]), None)
    if configuration is None:
        raise ModelError("La configuración del modelo no está en el protocolo")
    settings = _settings(protocol, configuration)
    fits = tuple(
        GoalFit(settings, {t: i for i, t in enumerate(f["teams"])}, np.array(f["beta"]), np.array(f["share"]), 0.0,
                f["pandemic_used"])
        for f in record["fits"])
    t = record["temperatures"]
    return Model(version, record["configuration"], date.fromisoformat(record["cutoff"]), record["data_version"],
                 (t[0], t[1]), fits, record["level"])


def load_active(paths: Paths, protocol: Any) -> Model:
    pointer = read_json(paths.models / "current.json")
    if pointer is None:
        raise ModelError("Todavía no hay un modelo activo")
    return load_version(paths.models, protocol, pointer["active"])


def activate(
    paths: Paths, protocol: Any, rules: dict[str, Any], model: Model, pairs: Sequence[tuple[str, str]],
    created: datetime,
) -> bool:
    """Guarda, vuelve a cargar y comprueba el modelo antes de activarlo. Devuelve False si ya estaba activo.

    `pairs` son los próximos partidos: sirven para comparar el modelo con el anterior.
    """
    pointer = read_json(paths.models / "current.json")
    if pointer is not None and pointer["active"] == model.version:
        return False
    if not pairs:
        raise ModelError("No hay partidos para comprobar el modelo")
    new = _check(model, pairs)
    if pointer is not None:
        old = load_version(paths.models, protocol, pointer["active"])
        # Un equipo sin partidos recientes no se puede comparar.
        common = [i for i, (h, a) in enumerate(pairs) if h in old.fits[0].teams and a in old.fits[0].teams]
        if common:
            change = float(np.abs(new[common] - _check(old, [pairs[i] for i in common])).max())
            if change > rules["max_model_change"]:
                raise ModelError(f"Una probabilidad cambió {100 * change:.1f} puntos. Se conserva el modelo anterior")
    body = _to_json(model, created)
    write_json(paths.models / f"{model.version}.json", {**body, "sha256": sha256(canonical_json(body))})
    if not np.array_equal(_check(load_version(paths.models, protocol, model.version), pairs), new):
        raise ModelError("El modelo guardado no da los mismos pronósticos")
    write_json(paths.models / "current.json",
               {"active": model.version, "previous": pointer["active"] if pointer else None, "pinned": False})
    return True


def _check(model: Model, pairs: Sequence[tuple[str, str]]) -> Array:
    """Probabilidades 1X2 de los partidos. Falla si alguna no es válida."""
    rows = []
    for fit in model.fits:
        if not np.all(np.isfinite(fit.beta)):
            raise ModelError("El modelo tiene valores no válidos")
    for home, away in pairs:
        if home not in model.fits[0].teams or away not in model.fits[0].teams:
            raise ModelError("Falta un equipo en el modelo")
        rows.append(model.fits[0].rates(home, away, False))
    matrix = calibrated(np.array(rows), model.fits[0].settings.max_goals, model.temperatures)
    p = outcome_probabilities(matrix)
    if not np.all(np.isfinite(p)) or np.any(p <= 0) or np.any(np.abs(p.sum(axis=1) - 1) > 1e-9):
        raise ModelError("El modelo da probabilidades no válidas")
    return p


def rollback(paths: Paths, protocol: Any) -> str:
    """Vuelve a la versión anterior y la mantiene hasta que se use `unpin`."""
    pointer = read_json(paths.models / "current.json")
    if pointer is None or pointer["previous"] is None:
        raise ModelError("No hay una versión anterior")
    load_version(paths.models, protocol, pointer["previous"])
    write_json(paths.models / "current.json",
               {"active": pointer["previous"], "previous": pointer["active"], "pinned": True})
    return pointer["previous"]


def unpin(paths: Paths) -> None:
    pointer = read_json(paths.models / "current.json")
    if pointer is None:
        raise ModelError("Todavía no hay un modelo activo")
    write_json(paths.models / "current.json", {**pointer, "pinned": False})


def is_pinned(paths: Paths) -> bool:
    pointer = read_json(paths.models / "current.json")
    return bool(pointer and pointer.get("pinned"))
