"""Modelo en vivo: coincide con la prueba, incertidumbre, mercados, activación y vuelta atrás. Datos inventados."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest
from threadpoolctl import threadpool_info, threadpool_limits

from plp.evaluation import walkforward as W
from plp.evaluation.protocol import Protocol
from plp.fsio import read_json, write_json
from plp.live import production as L
from plp.markets.settlement import expected
from plp.models.scores import outcome_probabilities
from test_validation import CONFIGURATIONS, P, synthetic

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
RULES = {**L.pilot_rules(), "uncertainty_samples": 30}
FROZEN = {"models": {"selected": {"configuration": CONFIGURATIONS[2],
                                  "temperatures": {"outcome": 0.9, "over_2.5": 1.1}}}}
CUTOFF = date(2012, 9, 4)
DAY = CUTOFF + timedelta(days=2)


@pytest.fixture(scope="module")
def p() -> Protocol:
    raw = copy.deepcopy(P.raw)
    raw["configurations"] = CONFIGURATIONS
    return Protocol(raw, "prueba")


def train(p, matches=None, cutoff=CUTOFF, data="d1"):
    return L.train(p, FROZEN, RULES, matches if matches is not None else synthetic(), cutoff, data)


@pytest.fixture(scope="module")
def model(p):
    return train(p)


def teams(model) -> list[tuple[str, str]]:
    last = [m for m in synthetic() if m.league == "PL" and m.season == "2012-13"]
    return [(m.home, m.away) for m in last[:6]]


def test_real_configuration_is_supported_and_informative():
    frozen = read_json(L.FROZEN)
    assert L._settings(P, frozen["models"]["selected"]["configuration"]).half_life == 365
    assert L.pilot_rules()["evaluable"] is False


def test_live_model_matches_the_test_code(p):
    """El pronóstico en vivo debe ser idéntico al que calcula el código de la prueba."""
    ms = synthetic()
    data = W.Data.create(p, ms, [])
    raw = W.predict_all(p, data, [2012], configurations=[CONFIGURATIONS[2]], log=lambda s: None, workers=1)
    rows = data.rows([2012])
    matrix, _ = W.apply_calibration(raw.raw["poisson-h365"], rows, (0.9, 1.1))
    one = L.train(p, FROZEN, {**RULES, "uncertainty_samples": 1}, ms, data.fixtures[rows[12]].day - timedelta(days=2),
                  "x")
    f = data.fixtures[rows[12]]
    live = L.predict(one, f.home, f.away, f.day, p["live"])
    assert live["outcomes"] == pytest.approx(outcome_probabilities(matrix[[12]])[0].tolist(), abs=1e-12)
    assert np.array(live["scores"]) == pytest.approx(matrix[12][:6, :6], abs=1e-12)


def test_training_is_reproducible_and_ignores_the_future(p, model):
    h, a = teams(model)[0]
    before = L.predict(model, h, a, DAY, p["live"])
    same = train(p, synthetic()[::-1])
    assert same.version == model.version and L.predict(same, h, a, DAY, p["live"]) == before
    future = [replace(m, home_goals=9) if m.day > CUTOFF else m for m in synthetic()]
    assert train(p, future).version == model.version
    last = max(m.day for m in synthetic() if m.day <= CUTOFF)
    past = [replace(m, home_goals=9) if m.day == last else m for m in synthetic()]
    assert train(p, past).version != model.version


def test_training_always_uses_one_thread(p, monkeypatch):
    """Con varios hilos cambian los últimos decimales, y con ellos la versión del modelo."""
    used = []
    original = L.fit_goals

    def spy(*args):
        used.extend(x["num_threads"] for x in threadpool_info() if x["user_api"] == "blas")
        return original(*args)

    monkeypatch.setattr(L, "fit_goals", spy)
    with threadpool_limits(4):
        train(p, synthetic())
    assert used and set(used) == {1}


def test_model_cannot_use_data_after_the_allowed_date(p, model):
    h, a = teams(model)[0]
    with pytest.raises(L.ModelError, match="posteriores"):
        L.predict(model, h, a, CUTOFF + timedelta(days=1), p["live"])
    assert L.predict(model, h, a, CUTOFF + timedelta(days=30), p["live"])
    for pair in ((h, h), (h, "otro")):
        with pytest.raises(L.ModelError):
            L.predict(model, *pair, DAY, p["live"])


def test_all_markets_are_coherent(p, model):
    h, a = teams(model)[1]
    r = L.predict(model, h, a, DAY, p["live"], extra=[("spreads", "home", 0.0), ("spreads", "away", 0.25)])
    o = {x["key"]: x for x in r["options"]}
    home, draw, away = r["outcomes"]
    assert home + draw + away == pytest.approx(1)
    assert o["h2h:home"]["probability"] == pytest.approx(home)
    assert o["double_chance:home_draw"]["probability"] == pytest.approx(home + draw)
    assert o["double_chance:home_away"]["probability"] == pytest.approx(home + away)
    assert o["spreads:home:-0.5"]["probability"] == pytest.approx(home)
    assert o["spreads:away:+0.5"]["probability"] == pytest.approx(draw + away)
    # En la línea 0, el empate devuelve la apuesta.
    assert o["spreads:home:+0"]["returned"] == pytest.approx(draw)
    assert o["spreads:home:+0"]["probability"] == pytest.approx(home / (home + away))
    assert o["spreads:away:+0.25"]["returned"] == pytest.approx(draw / 2)
    for line in ("1.5", "2.5", "3.5"):
        assert o[f"totals:over:{line}"]["probability"] + o[f"totals:under:{line}"]["probability"] == pytest.approx(1)
    assert o["both_score:yes"]["probability"] + o["both_score:no"]["probability"] == pytest.approx(1)
    for x in r["options"]:
        assert x["won"] + x["returned"] + x["lost"] == pytest.approx(1)
        assert 0 < x["low"] <= x["high"] < 1 and x["minimum_odds"] > x["fair_odds"] > 1
    assert len(o) == len(r["options"])


def test_options_match_the_general_settlement(model):
    rates = L._rates(model.fits[:1], "t0" if "t0" in model.fits[0].teams else list(model.fits[0].teams)[0],
                     list(model.fits[0].teams)[-1], DAY)
    m = L.calibrated(rates, 15, model.temperatures)
    for market, side, line in (("totals", "over", 2.25), ("spreads", "home", -0.75), ("h2h", "draw", None)):
        fast = np.tensordot(m, L._cells(16, market, side, line), axes=([1, 2], [0, 1]))[0]
        s = expected(m[0], market, side, line)
        assert fast == pytest.approx([s.won, s.returned, s.lost])


def test_uncertainty_has_the_requested_level_and_shrinks_with_more_data(p):
    h, a = teams(None)[0]

    def width(matches):
        model = L.train(p, FROZEN, {**RULES, "uncertainty_samples": 80}, matches, CUTOFF, "x")
        x = L.predict(model, h, a, DAY, p["live"])["options"][0]
        return x["high"] - x["low"]

    ms = synthetic()
    # Repetir cada fecha en días cercanos simula tener más datos.
    more = ms + [replace(m, day=m.day - timedelta(days=d), season=f"x{d}") for d in (1, 2, 3) for m in ms]
    assert 0 < width(more) < width(ms)


def test_resampling_keeps_whole_days():
    ms = synthetic()
    counts: dict = {}
    for m in L.resample_days(ms, np.random.default_rng(1)):
        counts[m.day, m.home] = counts.get((m.day, m.home), 0) + 1
    by_day: dict = {}
    for (day, _), n in counts.items():
        by_day.setdefault(day, set()).add(n)
    sizes = {d: sum(m.day == d for m in ms) for d in by_day}
    assert all(len(v) == 1 for v in by_day.values())
    assert all(sum(k[0] == d for k in counts) == sizes[d] for d in by_day)
    assert any(v != {1} for v in by_day.values())


def test_factors_and_strengths(p, model):
    h, a = teams(model)[0]
    factors = {f["id"]: f["change"] for f in L.predict(model, h, a, DAY, p["live"])["factors"]}
    assert set(factors) == {"strength", "home"}
    home = model.fits[0].beta[2]
    assert factors["home"] * home > 0       # El efecto tiene el mismo signo que la localía
    s = L.strengths(model, [h, a, "otro"])
    assert set(s) == {h, a}
    assert s[h]["attack"] + s[a]["attack"] == pytest.approx(0)


# Activación

def test_activation_saves_reloads_and_keeps_the_previous_version(paths, p, model):
    pairs = teams(model)
    assert L.activate(paths, p, RULES, model, pairs, NOW) is True
    assert L.activate(paths, p, RULES, model, pairs, NOW) is False
    loaded = L.load_active(paths, p)
    h, a = pairs[0]
    assert L.predict(loaded, h, a, DAY, p["live"]) == L.predict(model, h, a, DAY, p["live"])
    new = train(p, cutoff=CUTOFF + timedelta(days=7), data="d2")
    assert L.activate(paths, p, RULES, new, pairs, NOW)
    assert read_json(paths.models / "current.json") == {
        "active": new.version, "previous": model.version, "pinned": False}


def test_rollback_is_kept_until_it_is_released(paths, p, model):
    pairs = teams(model)
    with pytest.raises(L.ModelError):
        L.rollback(paths, p)
    L.activate(paths, p, RULES, model, pairs, NOW)
    with pytest.raises(L.ModelError, match="anterior"):
        L.rollback(paths, p)
    new = train(p, cutoff=CUTOFF + timedelta(days=7))
    L.activate(paths, p, RULES, new, pairs, NOW)
    assert L.rollback(paths, p) == model.version
    assert L.is_pinned(paths) and L.load_active(paths, p).version == model.version
    L.unpin(paths)
    assert not L.is_pinned(paths) and L.load_active(paths, p).version == model.version


def broken(model, change):
    return replace(model, version="nuevo", fits=(replace(model.fits[0], beta=change(model.fits[0].beta)),
                                                 *model.fits[1:]))


def test_bad_models_are_not_activated(paths, p, model):
    pairs = teams(model)
    L.activate(paths, p, RULES, model, pairs, NOW)

    def large(beta):
        out = beta.copy()
        out[L.HOME] += 1.0
        return out

    for change, text in ((large, "puntos"), (lambda b: b * np.nan, "no válidos")):
        with pytest.raises(L.ModelError, match=text):
            L.activate(paths, p, RULES, broken(model, change), pairs, NOW)
        assert L.load_active(paths, p).version == model.version
    with pytest.raises(L.ModelError, match="Falta un equipo"):
        L.activate(paths, p, RULES, replace(model, version="nuevo"), [("otro", pairs[0][0])], NOW)
    with pytest.raises(L.ModelError, match="No hay partidos"):
        L.activate(paths, p, RULES, replace(model, version="nuevo"), [], NOW)


def test_changed_or_missing_model_is_detected(paths, p, model):
    with pytest.raises(L.ModelError, match="Todavía"):
        L.load_active(paths, p)
    L.activate(paths, p, RULES, model, teams(model), NOW)
    f = paths.models / f"{model.version}.json"
    data = read_json(f)
    data["temperatures"][0] = 1.5
    write_json(f, data)
    with pytest.raises(L.ModelError, match="cambió"):
        L.load_active(paths, p)
    for content in (b"{}", b"[]", b"{", b"", bytes([255]), b'"x"', b"1"):
        f.write_bytes(content)
        with pytest.raises(L.ModelError, match="cambió"):
            L.load_active(paths, p)
    f.unlink()
    with pytest.raises(L.ModelError, match="Falta"):
        L.load_active(paths, p)


def test_unsupported_configuration_is_rejected(p):
    bad = {"models": {"selected": {"configuration": CONFIGURATIONS[1], "temperatures": {}}}}
    with pytest.raises(L.ModelError, match="no admite"):
        L.train(p, bad, RULES, synthetic(), CUTOFF, "x")
    with pytest.raises(L.ModelError, match="No hay partidos"):
        train(p, matches=[])


def test_pilot_cannot_be_marked_as_evidence(monkeypatch, tmp_path):
    f = tmp_path / "pilot.json"
    write_json(f, {**RULES, "evaluable": True})
    monkeypatch.setattr(L, "PILOT", f)
    with pytest.raises(L.ModelError, match="piloto"):
        L.pilot_rules()
