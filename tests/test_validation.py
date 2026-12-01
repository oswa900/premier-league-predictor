"""Selección, calibración y pronósticos en orden cronológico. Todos los datos son inventados."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from plp.data.reconcile import Match
from plp.evaluation import protocol
from plp.evaluation import validation as V
from plp.evaluation import walkforward as W
from plp.evaluation.bayes_check import round_robin
from plp.evaluation.metrics import block_standard_error, check_probabilities
from plp.evaluation.protocol import Protocol, ProtocolError
from plp.evaluation.selection import Losses, choose_in_family, compare_families, nested
from plp.fsio import canonical_json
from plp.models.goals import FitError
from plp.models.scores import outcome_probabilities, over_probability

P = protocol.load()


# Selección

def losses(means: dict[str, float], *, noise: float = 0.0, seasons=range(2016, 2024), n: int = 100) -> Losses:
    """Pérdidas con esas medias. El ruido es distinto en cada configuración."""
    rng = np.random.default_rng(1)
    season = np.repeat(list(seasons), n)
    day = np.arange(len(season)) // 5
    shared = rng.normal(1, 0.3, len(season))
    return Losses({k: shared + v + noise * rng.normal(size=len(season)) for k, v in means.items()}, season, day)


def test_family_keeps_the_first_option_within_one_standard_error():
    # Sin ruido, la diferencia es segura: gana la mejor aunque esté al final.
    assert choose_in_family(losses({"a": 0.01, "b": 0.005, "c": 0.0}), ["a", "b", "c"], range(2016, 2019)) == "c"
    # Si el ruido es grande, se prefiere la primera.
    noisy = losses({"a": 0.001, "b": 0.0005, "c": 0.0}, noise=0.5)
    best = min("abc", key=lambda k: noisy.values[k][noisy.season < 2019].mean())
    chosen = choose_in_family(noisy, ["a", "b", "c"], range(2016, 2019))
    rows = noisy.season < 2019
    for option in "abc":
        d = noisy.values[option][rows] - noisy.values[best][rows]
        within = option == best or d.mean() <= block_standard_error(d, list(noisy.day[rows]))
        if within:
            assert chosen == option
            break
        assert chosen != option


def test_selection_needs_every_season():
    with pytest.raises(ValueError, match="Faltan"):
        choose_in_family(losses({"a": 0}), ["a"], range(2014, 2017))


def test_nested_selection_only_uses_previous_seasons():
    base = losses({"a": 0.0, "b": 0.01})
    changed = copy.deepcopy(base)
    # "b" es mucho mejor desde 2019, así que solo puede elegirse a partir de 2020.
    changed.values["b"][changed.season >= 2019] -= 1.0
    before, _ = nested(base, ["a", "b"], [2019, 2020], 3)
    after, out = nested(changed, ["a", "b"], [2019, 2020], 3)
    assert before == {2019: "a", 2020: "a"} and after == {2019: "a", 2020: "b"}
    rows = np.isin(changed.season, [2019, 2020])
    expected = np.where(changed.season[rows] == 2019, changed.values["a"][rows], changed.values["b"][rows])
    assert np.array_equal(out, expected)


FAMILIES = {"frequency": ["frequency"], "elo": ["elo-k20"], "poisson": ["poisson-h365"]}


def compare(means: dict[str, float], edit=None, noise: float = 0.02):
    data = losses(means, noise=noise, n=380)
    if edit:
        edit(data)
    return compare_families(P, data, {k: v for k, v in FAMILIES.items() if v[0] in means})


def test_clear_improvements_replace_the_reference_in_order():
    winner, steps, choices, results = compare({"frequency": 0.06, "elo-k20": 0.03, "poisson-h365": 0.0})
    assert winner == "poisson"
    assert [(s["challenger"], s["incumbent"], s["accepted"]) for s in steps] == [
        ("elo", "frequency", True), ("poisson", "elo", True)]
    assert choices["elo"] == {y: "elo-k20" for y in range(2019, 2024)}
    assert len(results["elo"]) == 5 * 380
    # El nivel de error cuenta las 36 configuraciones, aunque aquí solo compitan tres.
    assert steps[0]["alpha"] == pytest.approx(0.05 / 36)


def test_equal_models_keep_the_simplest():
    winner, steps, _, _ = compare({"frequency": 0.0, "elo-k20": 0.0, "poisson-h365": 0.0})
    assert winner == "frequency" and not any(s["accepted"] for s in steps)


def test_each_rule_can_reject_by_itself():
    # Mejora segura, pero menor que 0.002.
    _, steps, _, _ = compare({"frequency": 0.0015, "elo-k20": 0.0}, noise=0.001)
    assert steps[0]["checks"] == {"improvement": False, "seasons": True, "upper_bound": True, "reality_check": True}

    # Mejora grande, pero solo en 3 de 5 temporadas.
    def three(data):
        for year, change in ((2019, -0.2), (2020, -0.2), (2021, -0.2), (2022, 0.02), (2023, 0.02)):
            data.values["elo-k20"][data.season == year] = (
                data.values["frequency"][data.season == year] + change)

    winner, steps, _, _ = compare({"frequency": 0.0, "elo-k20": 0.0}, three)
    assert winner == "frequency" and steps[0]["seasons_better"] == 3
    assert steps[0]["checks"] == {"improvement": True, "seasons": False, "upper_bound": True, "reality_check": True}


def test_uncertain_improvement_is_rejected():
    winner, steps, _, _ = compare({"frequency": 0.004, "elo-k20": 0.0}, noise=0.2)
    assert winner == "frequency" and not steps[0]["checks"]["upper_bound"]


def test_failed_families_and_reference_models_cannot_win():
    winner, steps, choices, _ = compare({"frequency": 0.05, "poisson-h365": 0.0})
    assert winner == "poisson" and "elo" not in choices and len(steps) == 1
    data = losses({"frequency": 0.05, "naive-bayes": 0.0}, n=380)
    winner, steps, _, _ = compare_families(
        P, data, {"frequency": ["frequency"], "naive_bayes": ["naive-bayes"]})
    assert winner == "frequency" and steps == []


# Pronósticos en orden cronológico

YEARS = range(2005, 2013)


def schedule(teams: list[str], year: int, league: str, rng: np.random.Generator) -> list[Match]:
    out = []
    for week, games in enumerate(round_robin(len(teams))):
        day = date(year, 8, 14) + timedelta(days=7 * week)
        for h, a in games:
            home, away = teams[h], teams[a]
            strength = 0.08 * (int(away[1:]) - int(home[1:]))
            out.append(Match(
                league, f"{year}-{(year + 1) % 100:02d}", day, home, away,
                int(rng.poisson(np.exp(0.35 + strength))), int(rng.poisson(np.exp(0.1 - strength))),
                ("x",), ("x",)))
    return out


def synthetic(last: int = 2012) -> list[Match]:
    """Dos ligas de 6 equipos. Cada año descienden y ascienden dos."""
    rng = np.random.default_rng(2)
    top, low = [f"t{i}" for i in range(6)], [f"t{i}" for i in range(6, 12)]
    out = []
    for year in range(2004, last + 1):
        out += schedule(top, year, "PL", rng) + schedule(low, year, "CH", rng)
        top, low = top[2:] + low[:2], low[2:] + top[:2]
    return out


CONFIGURATIONS = [
    {"id": "frequency", "family": "frequency"},
    {"id": "elo-k20", "family": "elo", "k": 20},
    {"id": "poisson-h365", "family": "poisson", "half_life": 365, "team_sd": 0.3},
    {"id": "dc-h365-s20", "family": "dixon_coles", "half_life": 365, "team_sd": 0.2},
    {"id": "bayes-q15", "family": "bayes", "yearly_sd": 0.15},
    {"id": "logit-base-c01", "family": "logistic", "groups": ["base"], "c": 0.1},
    {"id": "logit-all-c01", "family": "logistic",
     "groups": ["base", "form", "venue", "rest", "promoted", "manager"], "c": 0.1},
    {"id": "boost-base-l4", "family": "boosting", "groups": ["base"], "leaves": 4},
    {"id": "ensemble", "family": "ensemble", "members": ["elo-k20", "dc-h365-s20", "bayes-q15", "logit-base-c01"]},
]


@pytest.fixture(scope="module")
def small() -> Protocol:
    raw = copy.deepcopy(P.raw)
    raw["boosting"].update(iterations=10, min_samples_leaf=10)
    raw["configurations"] = CONFIGURATIONS
    return Protocol(raw, "prueba")


def run(p: Protocol, matches: list[Match], workers: int = 2, **kwargs) -> tuple[W.Data, W.Predictions]:
    data = W.Data.create(p, matches, [])
    return data, W.predict_all(p, data, range(2008, 2013), workers=workers, log=lambda s: None, **kwargs)


@pytest.fixture(scope="module")
def result(small):
    return run(small, synthetic())


def test_every_configuration_is_valid_and_only_requested_seasons_are_filled(result):
    data, out = result
    assert out.failures == {} and list(out.raw) == [c["id"] for c in CONFIGURATIONS]
    rows, other = data.rows(range(2008, 2013)), data.rows(range(2005, 2008))
    for key, raw in out.raw.items():
        check_probabilities(raw.outcomes[rows])
        assert np.isnan(raw.outcomes[other]).all(), key
        assert raw.matrix[rows].sum(axis=(1, 2)) == pytest.approx(1)
    for key in ("poisson-h365", "dc-h365-s20", "bayes-q15"):
        assert outcome_probabilities(out.raw[key].matrix[rows]) == pytest.approx(out.raw[key].outcomes[rows])


def test_result_does_not_depend_on_the_number_of_processes(small, result):
    _, other = run(small, synthetic(), workers=1)
    for key, raw in result[1].raw.items():
        assert np.array_equal(raw.outcomes, other.raw[key].outcomes, equal_nan=True), key
        assert np.array_equal(raw.matrix, other.raw[key].matrix, equal_nan=True), key


def test_result_does_not_depend_on_the_input_order(small, result):
    _, other = run(small, synthetic()[::-1])
    for key, raw in result[1].raw.items():
        assert np.array_equal(raw.outcomes, other.raw[key].outcomes, equal_nan=True), key


def test_whole_process_does_not_use_the_future(small, result):
    """Cambia resultados desde D−1 y comprueba todas las configuraciones, con la calibración incluida."""
    data, before = result
    target = int(data.rows([2012])[12])          # Un partido a mitad de temporada
    day = data.fixtures[target].day
    ms = synthetic()
    future = [replace(m, home_goals=9, away_goals=0) if m.day >= day - timedelta(days=1) else m for m in ms]
    last = max(m.day for m in ms if m.day <= day - timedelta(days=2))
    # Solo se cambia el último partido del local, y también quién gana. Si ambos equipos ganaran o perdieran los
    # mismos puntos, la diferencia de Elo no cambiaría.
    local = data.fixtures[target].home
    past = [
        replace(m, home_goals=0 if m.home_goals > m.away_goals else 9,
                away_goals=9 if m.home_goals > m.away_goals else 0) if m.day == last and local in (m.home, m.away) else m
        for m in ms
    ]
    same_data, same = run(small, future)
    _, changed = run(small, past)
    assert not np.array_equal(same_data.y, data.y)
    for key, raw in before.raw.items():
        assert np.array_equal(raw.outcomes[target], same.raw[key].outcomes[target]), key
        assert np.array_equal(raw.matrix[target], same.raw[key].matrix[target]), key
        a = W.calibrate(small, data, raw, [2012])
        b = W.calibrate(small, same_data, same.raw[key], [2012])
        assert np.array_equal(a.matrix[target], b.matrix[target]), key
        assert a.temperatures == b.temperatures
        # El pasado sí debe cambiar el pronóstico o la matriz de goles.
        assert not np.array_equal(raw.matrix[target], changed.raw[key].matrix[target]), key
    for key in ("frequency", "elo-k20", "bayes-q15", "logit-base-c01", "ensemble"):
        assert not np.array_equal(before.raw[key].outcomes[target], changed.raw[key].outcomes[target]), key


def test_classifiers_do_not_train_with_the_season_they_predict(small, result):
    data, _ = result
    x = np.random.default_rng(3).normal(size=(len(data.y), 1))
    c = {"id": "x", "family": "logistic", "c": 0.1}
    before, _ = W.classify(small, data, c, x, ["strength"], [2010])
    y = data.y.copy()
    y[data.season >= 2010] = 0
    after, _ = W.classify(small, replace(data, y=y), c, x, ["strength"], [2010])
    assert np.array_equal(before, after, equal_nan=True)
    y = data.y.copy()
    y[data.season == 2009] = 0
    after, _ = W.classify(small, replace(data, y=y), c, x, ["strength"], [2010])
    assert not np.array_equal(before, after, equal_nan=True)


def test_flag_rule_does_not_look_at_the_predicted_season(small, result):
    """Es el error de la versión 1 del protocolo: las variables futuras no pueden decidir qué indicador se usa."""
    data, _ = result
    rng = np.random.default_rng(4)
    x = np.stack([rng.normal(size=len(data.y)), rng.integers(0, 2, len(data.y)).astype(float)], axis=1)
    names = ["strength", "home_promoted"]
    raw = copy.deepcopy(small.raw)
    raw["data"]["min_special_cases"] = 5
    p = Protocol(raw, "prueba")
    c = {"id": "x", "family": "logistic", "c": 0.1}
    before, removed = W.classify(p, data, c, x, names, [2010])
    changed = x.copy()
    later = data.rows([2010])[1:]
    changed[later, 0] *= 50
    after, removed_after = W.classify(p, data, c, changed, names, [2010])
    first = data.rows([2010])[0]
    assert np.array_equal(before[first], after[first]) and removed == removed_after


def test_frequency_by_hand(small, result):
    data, out = result
    row = int(data.rows([2009])[3])
    cutoff = data.fixtures[row].day - timedelta(days=2)
    past = [m for m in data.matches if m.league == "PL" and m.day <= cutoff]
    counts = np.array([
        sum(m.home_goals > m.away_goals for m in past), sum(m.home_goals == m.away_goals for m in past),
        sum(m.home_goals < m.away_goals for m in past)])
    assert out.raw["frequency"].outcomes[row] == pytest.approx((counts + 1) / (len(past) + 3))
    over = W.running_frequency(data, np.array([row]), lambda m: [m.home_goals + m.away_goals > 2.5])
    assert over[0, 0] == pytest.approx((sum(m.home_goals + m.away_goals > 2 for m in past) + 1) / (len(past) + 2))


def test_ensemble_is_the_geometric_mean(result):
    data, out = result
    row = int(data.rows([2010])[0])
    members = CONFIGURATIONS[-1]["members"]
    product = np.prod([out.raw[m].outcomes[row] for m in members], axis=0) ** 0.25
    assert out.raw["ensemble"].outcomes[row] == pytest.approx(product / product.sum())


def test_calibration_uses_the_three_previous_seasons(small, result):
    data, out = result
    raw = out.raw["dc-h365-s20"]
    c = W.calibrate(small, data, raw, [2011, 2012])
    assert c.not_converged == 0
    assert c.temperatures[2012] == W.temperatures_from(small, data, raw, [2009, 2010, 2011])
    rows = data.rows([2012])
    check_probabilities(c.outcomes[rows])
    # El 1X2 mostrado y todos los demás mercados salen de la misma matriz.
    assert outcome_probabilities(c.matrix[rows]) == pytest.approx(c.outcomes[rows])
    from plp.evaluation.metrics import apply_temperature
    t = c.temperatures[2012]
    assert c.outcomes[rows] == pytest.approx(apply_temperature(raw.outcomes[rows], t[0]), abs=1e-9)
    over = over_probability(raw.matrix[rows], 2.5)
    expected = apply_temperature(np.stack([over, 1 - over], axis=1), t[1])[:, 0]
    assert over_probability(c.matrix[rows], 2.5) == pytest.approx(expected, abs=1e-9)
    assert np.isnan(c.outcomes[data.rows([2010])]).all()


def test_matrices_that_do_not_converge_are_used_unchanged(small, result, monkeypatch):
    data, out = result
    monkeypatch.setattr(W, "adjust", lambda m, p, o: (m, np.zeros(len(m), dtype=bool)))
    raw = out.raw["elo-k20"]
    c = W.calibrate(small, data, raw, [2012])
    rows = data.rows([2012])
    assert c.not_converged == len(rows)
    # Las métricas usan la matriz original, no el 1X2 del clasificador.
    assert c.outcomes[rows] == pytest.approx(outcome_probabilities(raw.matrix[rows]))
    assert not np.allclose(c.outcomes[rows], raw.outcomes[rows])


def test_failures_are_kept_and_the_ensemble_does_not_replace_members(small):
    # Si el modelo bayesiano no puede competir, el ensamble tampoco.
    only = [c for c in CONFIGURATIONS if c["id"] in ("elo-k20", "bayes-q15", "ensemble")]
    _, out = run(small, synthetic(), configurations=only, skip={"bayes-q15": "No pasó la simulación"})
    assert out.failures["bayes-q15"] == "No pasó la simulación"
    assert "Faltan miembros" in out.failures["ensemble"] and list(out.raw) == ["elo-k20"]


def test_a_fit_error_is_reported_instead_of_hidden(small, result, monkeypatch):
    data, _ = result
    monkeypatch.setattr(W, "_STATE", {"protocol": small, "data": data})

    def fail(*args):
        raise FitError("no convergió")

    monkeypatch.setattr(W, "fit_goals", fail)
    assert W._goals((CONFIGURATIONS[2], 2010)) == "no convergió"
    monkeypatch.setattr(W.BayesModel, "update_day", fail)
    assert W._bayes((CONFIGURATIONS[4], [2010])) == "no convergió"


# Informe completo

@pytest.fixture(scope="module")
def full(small):
    raw = copy.deepcopy(small.raw)
    raw["evaluation"].update(
        first_prediction_season=2006, outer_seasons=[2012, 2013, 2014, 2015, 2016], bootstrap_samples=200)
    return Protocol(raw, "prueba")


PASSED = {"passed": True}


@pytest.fixture(scope="module")
def report(full):
    data = W.Data.create(full, synthetic(2016), [])
    return data, *V.evaluate(full, data, PASSED, workers=2, log=lambda s: None)


def test_report_includes_every_configuration_and_rule(report, full):
    data, r, calibrated = report
    assert [c["id"] for c in r["configurations"]] == [c["id"] for c in CONFIGURATIONS]
    assert all(c["status"] == "ok" for c in r["configurations"])
    assert r["matches"]["outer"] == 5 * 30
    assert [s["challenger"] for s in r["selection"]["steps"]] == [
        "elo", "poisson", "dixon_coles", "bayes", "logistic", "boosting", "ensemble"]
    assert r["selection"]["configuration"]["family"] == r["selection"]["family"]
    assert r["elo_reference"]["configuration"]["id"] == "elo-k20"
    assert [g["added"] for g in r["feature_groups"]] == [["form", "venue", "rest", "promoted", "manager"]]
    assert r["families"]["frequency"]["versus_frequency"]["mean"] == 0
    # No contiene NaN ni infinitos.
    canonical_json(r)
    rows = data.rows([2016])
    for key, c in calibrated.items():
        assert r["configurations"][[x["id"] for x in CONFIGURATIONS].index(key)]["by_season"][2016] == pytest.approx(
            float(-np.log(c.outcomes[rows, data.y[rows]]).mean()))


def test_report_is_reproducible(report, full):
    data, r, calibrated = report
    other, again = V.evaluate(full, data, PASSED, workers=1, log=lambda s: None)
    assert canonical_json(other) == canonical_json(r)
    rows = data.rows([2012, 2016])
    assert V.prediction_fingerprint(data, calibrated, rows) == V.prediction_fingerprint(data, again, rows)


def test_failed_bayes_check_excludes_bayes_and_ensemble(full):
    data = W.Data.create(full, synthetic(2016), [])
    r, _ = V.evaluate(full, data, {"passed": False}, workers=2, log=lambda s: None)
    status = {c["id"]: c for c in r["configurations"]}
    assert status["bayes-q15"]["status"] == status["ensemble"]["status"] == "failed"
    assert "simulación" in status["bayes-q15"]["reason"]
    assert r["excluded_families"] == ["bayes", "ensemble"]
    assert not {"bayes", "ensemble"} & ({s["challenger"] for s in r["selection"]["steps"]} | set(r["families"]))


def test_goal_markets_by_hand(full):
    assert dict(zip(V.event_names(), V.match_events(2, 1))) == {
        "over_1.5": True, "over_2.5": True, "over_3.5": False, "both_score": True,
        "home_-1.5": False, "home_-0.5": True, "home_+0.5": True, "home_+1.5": True}
    m = np.zeros((1, 16, 16))
    m[0, 2, 1], m[0, 0, 1] = 0.75, 0.25
    assert V.event_probabilities(m)[0] == pytest.approx([0.75, 0.75, 0, 0.75, 0, 0.75, 0.75, 1.0])
    data = W.Data.create(full, synthetic(), [])
    rows = data.rows([2008])
    events, scores = V.goal_frequencies(full, data, rows)
    cutoff = data.fixtures[rows[5]].day - timedelta(days=2)
    past = [x for x in data.matches if x.league == "PL" and x.day <= cutoff]
    both = sum(x.home_goals > 0 and x.away_goals > 0 for x in past)
    assert events[5, 3] == pytest.approx((both + 1) / (len(past) + 2))
    draws = sum(x.home_goals == x.away_goals == 1 for x in past)
    assert scores[5, 1, 1] == pytest.approx((draws + 1) / (len(past) + 256))
    assert scores.sum(axis=(1, 2)) == pytest.approx(1)


def test_grid_edges_and_week_blocks():
    chosen = {c["id"]: c for c in P.configurations}
    assert V.grid_edges(P, chosen["elo-k30"]) == ["k = 30"]
    assert V.grid_edges(P, chosen["elo-k20"]) == [] == V.grid_edges(P, chosen["frequency"])
    assert V.grid_edges(P, chosen["dc-h180-s20"]) == ["half_life = 180"]
    # El 31/12/2018 pertenece a la primera semana ISO de 2019.
    assert V.week_blocks(np.array([date(2018, 12, 31).toordinal(), date(2019, 1, 6).toordinal()])) == [201901] * 2


def test_wrong_seasons_are_rejected(full):
    data = W.Data.create(full, synthetic(2015), [])
    with pytest.raises(ProtocolError, match="última temporada"):
        V.evaluate(full, data, PASSED, log=lambda s: None)


def test_only_the_protocol_data_version_is_accepted(paths):
    from plp.data.builds import publish
    from plp.data.reconcile import Result

    publish(paths, Result(matches=synthetic()), ["x"])
    with pytest.raises(ProtocolError, match="versión de los datos"):
        V.development_data(paths, P)


# Simulación previa del modelo bayesiano. Aquí solo se comprueba el calendario: la simulación se ejecuta aparte.

def test_round_robin_has_every_match_once():
    rounds = round_robin(20)
    games = [g for r in rounds for g in r]
    assert len(rounds) == 38 and len(games) == len(set(games)) == 380
    assert all(len({t for g in r for t in g}) == 20 for r in rounds)
