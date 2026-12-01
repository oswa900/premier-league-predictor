"""Prueba de resultados. Se usa una sola vez, con la configuración fijada antes de abrir los datos reservados.

No hay una opción para repetirla. Un intento fallido también cuenta como uso.
"""

from __future__ import annotations

import os
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from plp.data.builds import current, load_dev, load_sealed
from plp.data.managers import load_appointments
from plp.data.rawstore import RawStore
from plp.data.reconcile import Match
from plp.data.teams import Teams
from plp.evaluation import metrics as M
from plp.evaluation import protocol as protocol_module
from plp.evaluation.protocol import Protocol, ProtocolError
from plp.evaluation.validation import (
    code_fingerprint, detailed_metrics, difference, event_probabilities, goal_frequencies, goal_metrics,
)
from plp.evaluation.walkforward import Data, apply_calibration, predict_all
from plp.fsio import canonical_json, read_json, sha256, write_json
from plp.models.scores import outcome_probabilities
from plp.paths import PROJECT, Paths

FROZEN = "config/frozen.json"
USAGE = "test_usage.json"
RESULT = "test.json"
# Estas familias necesitan variables que esta prueba no prepara, como los técnicos de temporadas posteriores.
UNSUPPORTED = {"logistic", "boosting", "ensemble", "naive_bayes"}


class AlreadyUsed(ProtocolError):
    """La prueba ya se usó, aunque el intento haya fallado."""


def build_frozen(paths: Paths, protocol: Protocol) -> dict[str, Any]:
    """Configuración y huellas que se fijan antes de la prueba. No abre los datos reservados."""
    validation = read_json(paths.reports / "validation.json")
    if validation is None:
        raise ProtocolError("Falta ejecutar la validación")
    _, build = current(paths)
    code = code_fingerprint()
    if validation["code_sha256"] != code:
        raise ProtocolError("El código cambió después de la validación: hay que repetirla")
    expected = {"version": protocol["version"], "sha256": protocol.sha256}
    versions = {validation["data_version"], build["version"], protocol["data"]["build"]}
    if validation["protocol"] != expected or len(versions) != 1:
        raise ProtocolError("La validación no corresponde a este protocolo y a estos datos")
    results = validation["results"]
    if validation["results_sha256"] != sha256(canonical_json(results)):
        raise ProtocolError("El informe de validación fue modificado")
    elo = results["elo_reference"]
    if elo is None:
        raise ProtocolError("Elo no está disponible como referencia")

    def model(source: dict[str, Any]) -> dict[str, Any]:
        return {"configuration": source["configuration"], "temperatures": source["temperatures"]}

    if results["selection"]["family"] in UNSUPPORTED:
        raise ProtocolError("Esta prueba no admite la familia elegida")
    return {
        "protocol": validation["protocol"],
        "protocol_files": protocol_module.fingerprints(),
        "data": {"version": build["version"], "sha256": build["sha256"]},
        "code_sha256": code,
        "validation_sha256": validation["results_sha256"],
        "models": {"selected": model(results["selection"]), "elo": model(elo),
                   "frequency": model(results["frequency_reference"])},
        "test": protocol["test"],
    }


def score(
    protocol: Protocol, data: Data, models: dict[str, dict[str, Any]], seasons: Sequence[int], *,
    workers: int | None = None, log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Evalúa los modelos fijados. El ensayo y la prueba usan esta misma función."""
    configurations = {m["configuration"]["id"]: m["configuration"] for m in models.values()}
    if any(c["family"] in UNSUPPORTED for c in configurations.values()):
        raise ProtocolError("Esta prueba no admite una de las familias")
    if any(c not in protocol.configurations for c in configurations.values()):
        raise ProtocolError("Una configuración no está en el protocolo")
    predictions = predict_all(
        protocol, data, seasons, configurations=list(configurations.values()), workers=workers, log=log)
    if predictions.failures:
        raise ProtocolError(f"Falló un modelo de la prueba: {predictions.failures}")

    rows = data.rows(seasons)
    outcomes, matrices, out = {}, {}, {}
    for name, m in models.items():
        raw = predictions.raw[m["configuration"]["id"]]
        t = m["temperatures"]
        # Las temperaturas son fijas: no se vuelven a ajustar con los datos de la prueba.
        matrices[name], failed = apply_calibration(raw, rows, (t["outcome"], t["over_2.5"]))
        outcomes[name] = outcome_probabilities(matrices[name])
        out[name] = {
            "configuration": m["configuration"], "temperatures": t, "not_converged": failed,
            "metrics": detailed_metrics(protocol, data, rows, outcomes[name]),
            # Solo informa cuánto influyó la calibración. No se usa en ninguna decisión.
            "uncalibrated_log_loss": float(M.log_losses(raw.outcomes[rows], data.y[rows]).mean()),
        }
    losses = {name: M.log_losses(p, data.y[rows]) for name, p in outcomes.items()}
    against_elo = losses["selected"] - losses["elo"]
    bound = M.upper_bound(
        against_elo, list(data.day[rows]), protocol["evaluation"]["bootstrap_samples"], protocol.seed,
        protocol["test"]["alpha"])
    # Si se elige Elo o la frecuencia, la hipótesis no se puede cumplir.
    eligible = models["selected"]["configuration"]["family"] not in ("elo", "frequency")
    frequency_events, frequency_scores = goal_frequencies(protocol, data, rows)
    goals = {"historical_frequency": goal_metrics(protocol, data, rows, frequency_events, frequency_scores)}
    for name, matrix in matrices.items():
        goals[name] = goal_metrics(protocol, data, rows, event_probabilities(matrix), matrix)
    return {
        "matches": {
            "total": len(rows), "by_season": {int(s): len(data.rows([s])) for s in seasons},
            "first_day": date.fromordinal(int(data.day[rows].min())).isoformat(),
            "last_day": date.fromordinal(int(data.day[rows].max())).isoformat(),
        },
        "models": out,
        "comparisons": {
            "selected_vs_elo": difference(protocol, data, rows, against_elo),
            "selected_vs_frequency": difference(protocol, data, rows, losses["selected"] - losses["frequency"]),
            "elo_vs_frequency": difference(protocol, data, rows, losses["elo"] - losses["frequency"]),
        },
        "hypothesis": {
            "text": "El modelo elegido tiene menor log loss 1X2 que Elo", "alpha": protocol["test"]["alpha"],
            "upper_bound": bound, "eligible": eligible, "passed": bool(eligible and bound < 0),
        },
        "goals": goals,
        "market_comparison": "no disponible",
    }


def rehearse(
    paths: Paths, protocol: Protocol, *, workers: int | None = None, log: Callable[[str], None] = print
) -> dict[str, Any]:
    """Ensaya todo el cálculo con 2022-23 y 2023-24. No abre los datos reservados ni registra el uso.

    Las temperaturas se ajustaron con esas temporadas, así que sus resultados NO son una evaluación.
    """
    frozen = build_frozen(paths, protocol)
    data = _data(paths, protocol, load_dev(paths))
    return score(protocol, data, frozen["models"], [2022, 2023], workers=workers, log=log)


def _data(paths: Paths, protocol: Protocol, matches: list[Match]) -> Data:
    # Los modelos admitidos no usan los técnicos, así que bastan los nombramientos de desarrollo.
    last = protocol["evaluation"]["outer_seasons"][-1]
    appointments = load_appointments(RawStore(paths.raw), Teams.load(paths.config), 2000, last)
    return Data.create(protocol, matches, appointments)


def _git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise ProtocolError(f"Git no pudo comprobar el estado del proyecto: {args[0]}")
    return r.stdout.strip()


def published_commit(root: Path = PROJECT) -> str:
    """Exige que todo esté en un commit y que ese commit ya esté en GitHub."""
    if _git(root, "status", "--porcelain"):
        raise ProtocolError("Hay cambios sin commit. Todo debe quedar fijado antes de la prueba")
    _git(root, "ls-files", "--error-unmatch", FROZEN)
    head = _git(root, "rev-parse", "HEAD")
    # Se consulta GitHub directamente: la copia local de la rama remota podría estar desactualizada.
    remote = _git(root, "ls-remote", "origin", "refs/heads/main").split()
    if not remote or remote[0] != head:
        raise ProtocolError("El commit de la configuración todavía no está en GitHub")
    return head


def _record_usage(path: Path, record: dict[str, Any]) -> None:
    """Crea el registro solo si no existe. Dos procesos no pueden usar la prueba a la vez."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "xb") as f:
            f.write(canonical_json(record) + b"\n")
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        raise AlreadyUsed("La prueba ya se usó. No se puede repetir") from None


def run_final_test(
    paths: Paths, protocol: Protocol, *, root: Path = PROJECT, workers: int | None = None,
    log: Callable[[str], None] = print, commit: Callable[[Path], str] = published_commit,
) -> dict[str, Any]:
    usage_path = paths.reports / USAGE
    if usage_path.exists() or (paths.reports / RESULT).exists():
        raise AlreadyUsed("La prueba ya se usó. No se puede repetir")
    frozen = read_json(root / FROZEN)
    if frozen is None:
        raise ProtocolError("Falta fijar la configuración")
    if canonical_json(frozen) != canonical_json(build_frozen(paths, protocol)):
        raise ProtocolError("La configuración fijada no coincide con el protocolo, los datos, el código o la validación")
    head = commit(root)
    dev = load_dev(paths)

    usage = {
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "commit": head,
        "frozen_sha256": sha256(canonical_json(frozen)), "status": "started",
    }
    # A partir de aquí, la prueba cuenta como usada aunque falle.
    _record_usage(usage_path, usage)
    try:
        test = protocol["test"]
        last_day = date.fromisoformat(test["last_match_day"])
        sealed = [m for m in load_sealed(paths) if m.day <= last_day]
        data = _data(paths, protocol, [*dev, *sealed])
        results = score(protocol, data, frozen["models"], test["seasons"], workers=workers, log=log)
        if code_fingerprint() != frozen["code_sha256"]:
            raise ProtocolError("El código cambió durante la prueba")
        report = {
            "protocol": frozen["protocol"], "data_version": frozen["data"]["version"],
            "code_sha256": frozen["code_sha256"], "frozen_sha256": usage["frozen_sha256"], "commit": head,
            "started_at": usage["started_at"],
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "results_sha256": sha256(canonical_json(results)), "results": results,
        }
        # El informe solo contiene totales: no incluye los resultados de cada partido.
        write_json(paths.reports / RESULT, report)
    except BaseException as e:
        write_json(usage_path, {**usage, "status": "failed", "error": type(e).__name__})
        raise
    write_json(usage_path, {**usage, "status": "completed", "results_sha256": report["results_sha256"]})
    return report
