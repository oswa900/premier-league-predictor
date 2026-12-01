"""Prueba única: huellas, registro previo, fallos y separación. Todos los datos son inventados."""

from __future__ import annotations

import copy
import subprocess
from datetime import date

import numpy as np
import pytest

from plp.data import builds
from plp.data.builds import publish
from plp.data.reconcile import Result
from plp.evaluation import final_test as F
from plp.evaluation import validation as V
from plp.evaluation import walkforward as W
from plp.evaluation.protocol import Protocol, ProtocolError
from plp.fsio import canonical_json, read_json, sha256, write_json
from test_validation import CONFIGURATIONS, P, synthetic

SEAL = date(2011, 6, 1)
QUIET = {"log": lambda s: None, "workers": 2}
MODELS = {
    "selected": {"configuration": CONFIGURATIONS[2], "temperatures": {"outcome": 0.9, "over_2.5": 1.1}},
    "elo": {"configuration": CONFIGURATIONS[1], "temperatures": {"outcome": 1.0, "over_2.5": 1.1}},
    "frequency": {"configuration": CONFIGURATIONS[0], "temperatures": {"outcome": 1.0, "over_2.5": 1.1}},
}


@pytest.fixture
def ready(paths, monkeypatch, tmp_path):
    """Proyecto inventado, con la configuración ya fijada y sin datos reales."""
    monkeypatch.setattr(builds, "SEAL_DATE", SEAL)
    monkeypatch.setattr(F, "load_appointments", lambda *a: [])
    monkeypatch.setattr(F.Teams, "load", lambda *a: None)
    build = publish(paths, Result(matches=synthetic()), ["x"])
    raw = copy.deepcopy(P.raw)
    raw["configurations"] = copy.deepcopy(CONFIGURATIONS)
    raw["data"]["build"] = build["version"]
    raw["evaluation"]["bootstrap_samples"] = 200
    raw["test"].update(seasons=[2011, 2012], last_match_day="2012-09-11")
    protocol = Protocol(raw, "prueba")
    results = {
        "selection": {"family": "poisson", **MODELS["selected"]}, "elo_reference": MODELS["elo"],
        "frequency_reference": MODELS["frequency"],
    }
    write_json(paths.reports / "validation.json", {
        "protocol": {"version": protocol["version"], "sha256": "prueba"}, "data_version": build["version"],
        "code_sha256": V.code_fingerprint(), "results": results, "results_sha256": sha256(canonical_json(results)),
    })
    root = tmp_path / "raiz"
    write_json(root / F.FROZEN, F.build_frozen(paths, protocol))
    return paths, protocol, root


def run(ready, **changes):
    paths, protocol, root = ready
    return F.run_final_test(paths, protocol, root=root, **{"commit": lambda r: "abc", **QUIET, **changes})


def test_complete_run_is_recorded_and_cannot_be_repeated(ready, monkeypatch):
    paths = ready[0]
    real = F.load_sealed

    def check_first(p):
        # El registro ya debe existir cuando se abren los datos reservados.
        assert read_json(paths.reports / F.USAGE)["status"] == "started"
        return real(p)

    monkeypatch.setattr(F, "load_sealed", check_first)
    report = run(ready)
    r = report["results"]
    usage = read_json(paths.reports / F.USAGE)
    assert usage["status"] == "completed" and usage["results_sha256"] == report["results_sha256"]
    assert usage["commit"] == "abc"
    saved = read_json(paths.reports / F.RESULT)
    assert saved["results_sha256"] == report["results_sha256"]
    assert r["matches"]["by_season"] == {2011: 30, 2012: 15} and r["matches"]["last_day"] == "2012-09-11"
    assert r["market_comparison"] == "no disponible" and set(r["models"]) == {"selected", "elo", "frequency"}
    assert r["hypothesis"]["passed"] == (r["hypothesis"]["upper_bound"] < 0)
    before = (paths.reports / F.RESULT).read_bytes()
    monkeypatch.setattr(F, "load_sealed", lambda p: pytest.fail("Se abrieron los datos otra vez"))
    with pytest.raises(F.AlreadyUsed):
        run(ready)
    assert (paths.reports / F.RESULT).read_bytes() == before


def test_failed_attempt_also_counts(ready, monkeypatch):
    paths = ready[0]

    def fail(*args, **kwargs):
        raise RuntimeError("detalle interno")

    monkeypatch.setattr(F, "score", fail)
    with pytest.raises(RuntimeError):
        run(ready)
    usage = read_json(paths.reports / F.USAGE)
    assert usage["status"] == "failed" and usage["error"] == "RuntimeError" and "detalle" not in str(usage)
    with pytest.raises(F.AlreadyUsed):
        run(ready)


def test_interrupted_attempt_also_counts(ready):
    F._record_usage(ready[0].reports / F.USAGE, {"status": "started"})
    with pytest.raises(F.AlreadyUsed):
        run(ready)
    with pytest.raises(F.AlreadyUsed):
        F._record_usage(ready[0].reports / F.USAGE, {"status": "started"})


def change_frozen(ready):
    f = ready[2] / F.FROZEN
    data = read_json(f)
    data["models"]["selected"]["temperatures"]["outcome"] = 1.0
    write_json(f, data)


def change_validation(ready):
    f = ready[0].reports / "validation.json"
    data = read_json(f)
    data["results"]["selection"]["temperatures"]["outcome"] = 1.0
    write_json(f, data)


def change_data(ready):
    publish(ready[0], Result(matches=synthetic()[:-1]), ["x"])


def change_protocol(ready):
    ready[1].raw["test"]["last_match_day"] = "2012-12-31"


def remove_frozen(ready):
    (ready[2] / F.FROZEN).unlink()


@pytest.mark.parametrize("change", [change_frozen, change_validation, change_data, change_protocol, remove_frozen])
def test_any_mismatch_stops_before_the_test_is_used(ready, monkeypatch, change):
    change(ready)
    monkeypatch.setattr(F, "load_sealed", lambda p: pytest.fail("Se abrieron los datos"))
    with pytest.raises(ProtocolError):
        run(ready)
    assert not (ready[0].reports / F.USAGE).exists()


def test_changed_code_stops_before_the_test_is_used(ready, monkeypatch):
    monkeypatch.setattr(F, "code_fingerprint", lambda: "otro")
    with pytest.raises(ProtocolError, match="repetirla"):
        run(ready)
    assert not (ready[0].reports / F.USAGE).exists()


def test_unpublished_commit_stops_before_the_test_is_used(ready):
    def fail(root):
        raise ProtocolError("no está en GitHub")

    with pytest.raises(ProtocolError, match="GitHub"):
        run(ready, commit=fail)
    assert not (ready[0].reports / F.USAGE).exists()


def test_freezing_and_rehearsal_never_open_the_sealed_data(ready, monkeypatch):
    paths, protocol, _ = ready
    folder, _ = builds.current(paths)
    (folder / "sealed.sqlite").unlink()
    monkeypatch.setattr(F, "load_sealed", lambda p: pytest.fail("Se abrieron los datos"))
    F.build_frozen(paths, protocol)
    seen = []
    monkeypatch.setattr(F, "score", lambda p, d, m, s, **k: seen.append((max(d.season), s)) or {})
    F.rehearse(paths, protocol, **QUIET)
    assert seen == [(2010, [2022, 2023])] and not (paths.reports / F.USAGE).exists()


def test_temperatures_are_fixed_and_the_future_does_not_change_past_forecasts(ready):
    _, protocol, _ = ready
    ms = [m for m in synthetic() if m.day <= date(2012, 9, 11)]
    data = W.Data.create(protocol, ms, [])
    r = F.score(protocol, data, MODELS, [2011, 2012], **QUIET)
    assert r["models"]["selected"]["temperatures"] == MODELS["selected"]["temperatures"]
    # Debe coincidir con los pronósticos calculados por separado con las mismas temperaturas.
    raw = W.predict_all(
        protocol, data, [2011, 2012], configurations=[CONFIGURATIONS[2]], **QUIET).raw["poisson-h365"]
    rows = data.rows([2011, 2012])
    matrix, _ = W.apply_calibration(raw, rows, (0.9, 1.1))
    p = V.S.outcome_probabilities(matrix)
    assert r["models"]["selected"]["metrics"]["log_loss"] == pytest.approx(
        float(-np.log(p[np.arange(len(rows)), data.y[rows]]).mean()))
    # Una temporada da lo mismo aunque todavía no exista la siguiente.
    first = W.Data.create(protocol, [m for m in ms if m.day < date(2012, 6, 1)], [])
    alone = F.score(protocol, first, MODELS, [2011], **QUIET)
    for name in MODELS:
        assert alone["models"][name]["metrics"]["log_loss"] == pytest.approx(
            r["models"][name]["metrics"]["by_season"][2011]["log_loss"], abs=1e-12)


def test_a_reference_cannot_pass_the_hypothesis(ready):
    _, protocol, _ = ready
    data = W.Data.create(protocol, synthetic(2011), [])
    r = F.score(protocol, data, {**MODELS, "selected": MODELS["frequency"]}, [2011], **QUIET)
    assert r["hypothesis"]["eligible"] is False and r["hypothesis"]["passed"] is False


def test_unsupported_or_unknown_configurations_are_rejected(ready):
    _, protocol, _ = ready
    data = W.Data.create(protocol, synthetic(2011), [])
    for bad in (CONFIGURATIONS[5], {**CONFIGURATIONS[2], "half_life": 100}):
        models = {**MODELS, "selected": {**MODELS["selected"], "configuration": bad}}
        with pytest.raises(ProtocolError):
            F.score(protocol, data, models, [2011], **QUIET)


def test_commit_must_be_clean_and_published(tmp_path):
    def git(where, *args):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *args], cwd=where, check=True,
                       capture_output=True)

    # Usa un repositorio remoto local, sin internet.
    remote, root = tmp_path / "remoto", tmp_path / "local"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "remote", "add", "origin", str(remote))
    write_json(root / F.FROZEN, {"a": 1})
    with pytest.raises(ProtocolError, match="sin commit"):
        F.published_commit(root)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "x")
    with pytest.raises(ProtocolError, match="GitHub"):
        F.published_commit(root)
    git(root, "push", "-q", "origin", "main")
    assert len(F.published_commit(root)) == 40
    (root / "otro.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ProtocolError, match="sin commit"):
        F.published_commit(root)
