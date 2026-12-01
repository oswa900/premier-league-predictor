"""Validación completa e informe. Solo usa datos de desarrollo y publica todas las configuraciones."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
from numpy.typing import NDArray

from plp.data.builds import SEAL_DATE, current, load_dev
from plp.data.managers import load_appointments
from plp.data.rawstore import RawStore
from plp.data.reconcile import Match
from plp.data.teams import Teams
from plp.evaluation import metrics as M
from plp.evaluation.bayes_check import check_bayes
from plp.evaluation.protocol import Protocol, ProtocolError
from plp.evaluation.selection import Losses, choose_in_family, compare_families, nested
from plp.evaluation.walkforward import (
    Calibrated, Data, calibrate, predict_all, running_frequency, temperatures_from,
)
from plp.fsio import canonical_json, sha256, write_json
from plp.models import scores as S
from plp.paths import PROJECT, Paths

Array = NDArray[np.float64]
Rows = NDArray[np.int64]

LINES = (1.5, 2.5, 3.5)
HANDICAPS = (-1.5, -0.5, 0.5, 1.5)
CODE = ("src/plp/models/*.py", "src/plp/evaluation/*.py", "src/plp/data/*.py", "src/plp/sources/parsers.py",
        "src/plp/sources/managers.py", "src/plp/fsio.py", "requirements.lock")


def code_fingerprint(root: Path = PROJECT) -> str:
    """Huella del código que puede cambiar los resultados. Los saltos de línea no la modifican."""
    files = sorted({p for pattern in CODE for p in root.glob(pattern)})
    return sha256(canonical_json({
        p.relative_to(root).as_posix(): sha256(p.read_bytes().replace(b"\r\n", b"\n")) for p in files}))


# Métricas

def week_blocks(days: Rows) -> list[int]:
    return [(c := date.fromordinal(int(d)).isocalendar()).year * 100 + c.week for d in days]


def outcome_metrics(protocol: Protocol, p: Array, y: Rows) -> dict[str, Any]:
    return {
        "matches": len(y), "log_loss": float(M.log_losses(p, y).mean()), "rps": float(M.rps_scores(p, y).mean()),
        "brier": float(M.brier_scores(p, y).mean()), "accuracy": M.accuracy(p, y),
        "ece": M.ece(p, y, protocol["evaluation"]["ece_bins"]),
    }


def detailed_metrics(protocol: Protocol, data: Data, rows: Rows, p: Array) -> dict[str, Any]:
    """Resultados en total, por temporada y con y sin la pandemia."""
    y, season = data.y[rows], data.season[rows]
    first, last = (d.toordinal() for d in protocol.pandemic)
    special = (data.day[rows] >= first) & (data.day[rows] <= last)
    out = {
        **outcome_metrics(protocol, p, y),
        "calibration_line": dict(zip(("home", "draw", "away"), M.calibration_line(p, y))),
        "by_season": {int(s): outcome_metrics(protocol, p[season == s], y[season == s]) for s in np.unique(season)},
    }
    for name, where in (("pandemic", special), ("without_pandemic", ~special)):
        out[name] = outcome_metrics(protocol, p[where], y[where]) if where.any() else None
    return out


def difference(protocol: Protocol, data: Data, rows: Rows, values: Array) -> dict[str, Any]:
    """Media e intervalos de una diferencia por partido. El análisis por semanas no cambia ninguna decisión."""
    samples = protocol["evaluation"]["bootstrap_samples"]
    return {
        "mean": float(values.mean()),
        "interval_dates": M.interval(values, list(data.day[rows]), samples, protocol.seed),
        "interval_weeks": M.interval(values, week_blocks(data.day[rows]), samples, protocol.seed),
    }


def event_names() -> list[str]:
    return [*(f"over_{x}" for x in LINES), "both_score", *(f"home_{x:+}" for x in HANDICAPS)]


def match_events(home: int, away: int) -> list[bool]:
    return [*(home + away > x for x in LINES), home > 0 and away > 0, *(home - away + x > 0 for x in HANDICAPS)]


def event_probabilities(matrix: Array) -> Array:
    return np.stack([
        *(S.over_probability(matrix, x) for x in LINES), S.both_score_probability(matrix),
        *(S.handicap_probability(matrix, x) for x in HANDICAPS),
    ], axis=1)


def goal_frequencies(protocol: Protocol, data: Data, rows: Rows) -> tuple[Array, Array]:
    """Frecuencia permitida de cada mercado y de cada marcador."""
    size = protocol["goals"]["max_goals"] + 1

    def cells(m: Match) -> list[bool]:
        out = [False] * (size * size)
        out[m.home_goals * size + m.away_goals] = True
        return out

    events = running_frequency(data, rows, lambda m: match_events(m.home_goals, m.away_goals))
    scores = running_frequency(data, rows, cells)
    return events, (scores / scores.sum(axis=1, keepdims=True)).reshape(-1, size, size)


def goal_metrics(protocol: Protocol, data: Data, rows: Rows, events: Array, matrix: Array) -> dict[str, Any]:
    goals = data.goals[rows]
    happened = np.array([match_events(int(h), int(a)) for h, a in goals])
    out: dict[str, Any] = {}
    for k, name in enumerate(event_names()):
        p = np.stack([events[:, k], 1 - events[:, k]], axis=1)
        y = (~happened[:, k]).astype(np.int64)
        out[name] = {
            "log_loss": float(M.log_losses(p, y).mean()),
            # Con dos opciones, la suma de los errores cuadráticos es el doble del error de la opción "sí".
            "brier": float(M.brier_scores(p, y).mean()),
            "ece": M.ece(p, y, protocol["evaluation"]["ece_bins"]), "rate": float(happened[:, k].mean()),
        }
    exact = matrix[np.arange(len(rows)), goals[:, 0], goals[:, 1]]
    out["exact_score"] = {"log_loss": float(-np.log(exact).mean())}
    return out


# Informe

def grid_edges(protocol: Protocol, chosen: dict[str, Any]) -> list[str]:
    """Valores elegidos que están en un límite de la búsqueda. Se informan, pero la búsqueda no se amplía."""
    family = protocol.family(chosen["family"])
    out = []
    for key, value in chosen.items():
        options = sorted({c[key] for c in family}) if isinstance(value, (int, float)) else []
        if len(options) > 2 and value in (options[0], options[-1]):
            out.append(f"{key} = {value}")
    return out


def combine(data: Data, calibrated: dict[str, Calibrated], choices: dict[int, str], rows: Rows) -> tuple[Array, Array]:
    """Pronósticos externos de una familia, con la configuración elegida para cada temporada."""
    p = np.empty((len(rows), 3))
    size = next(iter(calibrated.values())).matrix.shape[1]
    matrix = np.empty((len(rows), size, size))
    for season, key in choices.items():
        where = data.season[rows] == season
        p[where] = calibrated[key].outcomes[rows[where]]
        matrix[where] = calibrated[key].matrix[rows[where]]
    return p, matrix


def evaluate(
    protocol: Protocol, data: Data, bayes: dict[str, Any], *, workers: int | None = None,
    log: Callable[[str], None] = print,
) -> tuple[dict[str, Any], dict[str, Calibrated]]:
    """Calcula todo el informe. No lee ni escribe archivos."""
    e = protocol["evaluation"]
    outer, inner = e["outer_seasons"], e["inner_seasons"]
    last = outer[-1]
    if max(data.season) != last:
        raise ProtocolError("Los datos no terminan en la última temporada externa")
    predicted = range(e["first_prediction_season"], last + 1)
    ready = range(outer[0] - inner, last + 1)
    if ready[0] - e["calibration_seasons"] < predicted[0]:
        raise ProtocolError("Faltan temporadas para calibrar la primera selección")

    skip = {} if bayes["passed"] else {
        c["id"]: "La familia no pasó la simulación previa" for c in protocol.family("bayes")}
    predictions = predict_all(protocol, data, predicted, skip=skip, workers=workers, log=log)
    calibrated = {k: calibrate(protocol, data, raw, ready) for k, raw in predictions.raw.items()}
    log("Calibración: lista")

    rows, scored = data.rows(outer), data.rows(ready)
    losses = Losses(
        {k: M.log_losses(c.outcomes[scored], data.y[scored]) for k, c in calibrated.items()},
        data.season[scored], data.day[scored])
    available = [c for c in protocol.configurations if c["id"] in calibrated]
    families: dict[str, list[str]] = {}
    for c in available:
        families.setdefault(c["family"], []).append(c["id"])
    # Una familia solo compite si todas sus configuraciones funcionaron: no se puede quitar una de las enumeradas.
    broken = {c["family"] for c in protocol.configurations if c["id"] not in calibrated}
    allowed = {
        k: v for k, v in families.items() if k in protocol["selection"]["family_order"] and k not in broken}
    winner, steps, choices, nested_losses = compare_families(protocol, losses, allowed)

    final_seasons = range(last - inner + 1, last + 1)

    def final(family: str) -> dict[str, Any]:
        key = choose_in_family(losses, allowed[family], final_seasons)
        chosen = next(c for c in protocol.configurations if c["id"] == key)
        t = temperatures_from(
            protocol, data, predictions.raw[key], range(last - e["calibration_seasons"] + 1, last + 1))
        return {"configuration": chosen, "temperatures": {"outcome": t[0], "over_2.5": t[1]},
                "grid_edges": grid_edges(protocol, chosen)}

    configurations = []
    for c in protocol.configurations:
        key = c["id"]
        if key not in calibrated:
            configurations.append({**c, "status": "failed", "reason": predictions.failures[key]})
            continue
        raw = predictions.raw[key].outcomes[rows]
        configurations.append({
            **c, "status": "ok",
            "selectable": c["family"] in allowed,
            "uncalibrated_log_loss": float(M.log_losses(raw, data.y[rows]).mean()),
            "outer": outcome_metrics(protocol, calibrated[key].outcomes[rows], data.y[rows]),
            "by_season": {
                int(s): float(M.log_losses(calibrated[key].outcomes[data.rows([s])], data.y[data.rows([s])]).mean())
                for s in outer},
            "temperatures": {int(s): list(t) for s, t in calibrated[key].temperatures.items()},
            "not_converged": calibrated[key].not_converged,
            "removed_features": {int(s): v for s, v in predictions.removed.get(key, {}).items()},
        })

    family_report: dict[str, Any] = {}
    frequency_events, frequency_scores = goal_frequencies(protocol, data, rows)
    goals = {"historical_frequency": goal_metrics(protocol, data, rows, frequency_events, frequency_scores)}
    reference = nested_losses["frequency"]
    reported = {k: v for k, v in choices.items()}
    for name in protocol["selection"]["reference_only"]:
        # Las referencias didácticas se publican, pero nunca entran en la comparación.
        if name in families:
            reported[name], nested_losses[name] = nested(losses, families[name], outer, inner)
    for name, chosen in reported.items():
        p, matrix = combine(data, calibrated, chosen, rows)
        family_report[name] = {
            "choices": {int(s): key for s, key in chosen.items()}, "selectable": name in allowed,
            "metrics": detailed_metrics(protocol, data, rows, p),
            "versus_frequency": difference(protocol, data, rows, nested_losses[name] - reference),
        }
        if "elo" in nested_losses:
            family_report[name]["versus_elo"] = difference(
                protocol, data, rows, nested_losses[name] - nested_losses["elo"])
        goals[name] = goal_metrics(protocol, data, rows, event_probabilities(matrix), matrix)

    groups = []
    for c in protocol.family("logistic"):
        extra = [g for g in c["groups"] if g != "base"]
        base = next((b for b in protocol.family("logistic") if b["groups"] == ["base"] and b["c"] == c["c"]), None)
        if not extra or base is None or c["id"] not in calibrated or base["id"] not in calibrated:
            continue
        outside = np.isin(losses.season, outer)
        groups.append({
            "added": extra, "c": c["c"], "id": c["id"],
            **difference(protocol, data, rows,
                         losses.values[c["id"]][outside] - losses.values[base["id"]][outside]),
        })

    report = {
        "bayes_check": bayes,
        "matches": {"classifier_and_prediction": len(data.y), "outer": len(rows)},
        "configurations": configurations,
        "excluded_families": sorted(broken),
        "families": family_report,
        "selection": {"steps": steps, "family": winner, **final(winner)},
        "elo_reference": final("elo") if "elo" in allowed else None,
        "frequency_reference": final("frequency"),
        "feature_groups": groups,
        "goals": goals,
    }
    return report, calibrated


def prediction_fingerprint(data: Data, calibrated: dict[str, Calibrated], rows: Rows) -> str:
    """Huella exacta de los pronósticos finales. Permite comprobar que otra ejecución dio lo mismo."""
    return sha256(canonical_json({
        "matches": [[f.day.isoformat(), f.home, f.away] for f in (data.fixtures[i] for i in rows)],
        "outcomes": {k: sha256(c.outcomes[rows].astype("<f8").tobytes()) for k, c in sorted(calibrated.items())},
        "matrices": {k: sha256(c.matrix[rows].astype("<f8").tobytes()) for k, c in sorted(calibrated.items())},
    }))


def development_data(paths: Paths, protocol: Protocol) -> Data:
    """Carga solo los datos de desarrollo de la versión que indica el protocolo."""
    _, report = current(paths)
    if report["version"] != protocol["data"]["build"]:
        raise ProtocolError("La versión de los datos no es la que indica el protocolo")
    if protocol["data"]["seal_date"] != SEAL_DATE.isoformat():
        raise ProtocolError("La fecha de separación no es la que indica el protocolo")
    matches = load_dev(paths)
    last = protocol["evaluation"]["outer_seasons"][-1]
    appointments = load_appointments(RawStore(paths.raw), Teams.load(paths.config), 2000, last)
    return Data.create(protocol, matches, appointments)


def run_validation(
    paths: Paths, protocol: Protocol, *, workers: int | None = None, log: Callable[[str], None] = print
) -> dict[str, Any]:
    data = development_data(paths, protocol)
    code = code_fingerprint()
    log("Simulación previa del modelo bayesiano...")
    bayes = check_bayes(protocol)
    log(f"Modelo bayesiano: {'puede competir' if bayes['passed'] else 'NO puede competir'}")
    results, calibrated = evaluate(protocol, data, bayes, workers=workers, log=log)
    if code_fingerprint() != code:
        raise ProtocolError("El código cambió durante la validación")
    e = protocol["evaluation"]
    rows = data.rows(range(e["outer_seasons"][0] - e["inner_seasons"], e["outer_seasons"][-1] + 1))
    results["predictions_sha256"] = prediction_fingerprint(data, calibrated, rows)
    report = {
        "protocol": {"version": protocol["version"], "sha256": protocol.sha256},
        "data_version": protocol["data"]["build"],
        "code_sha256": code,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "results_sha256": sha256(canonical_json(results)),
        "results": results,
    }
    # El informe solo contiene totales: no incluye los resultados de cada partido.
    write_json(paths.reports / "validation.json", report)
    return report
