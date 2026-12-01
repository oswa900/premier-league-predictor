"""Métricas, marcadores, modelos y variables. Usa ejemplos hechos a mano y datos inventados."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from math import exp, factorial, log

import numpy as np
import pytest
from scipy.optimize import minimize
from scipy.stats import poisson as scipy_poisson

from plp.data.managers import Appointment
from plp.evaluation import metrics as M
from plp.evaluation import protocol
from plp.models import goals as G
from plp.models import scores as S
from plp.models.bayes import GAP, HOME, PL, BayesModel, BayesSettings, group_days
from plp.models.classifiers import make_factory, train
from plp.models.features import FeatureBuilder, Fixture, TeamHistory, elo_by_cutoff, elo_difference
from plp.models.reference import EloParams, elo_ratings

P = protocol.load()


@dataclass(frozen=True)
class Game:
    league: str
    day: date
    home: str
    away: str
    home_goals: int
    away_goals: int


def games(n_days: int = 120, seed: int = 1, start: date = date(2010, 8, 1), teams: int = 10) -> list[Game]:
    """Partidos inventados. La mitad de los equipos empieza en Championship y después suben dos."""
    rng = np.random.default_rng(seed)
    out = []
    for d in range(n_days):
        day = start + timedelta(days=4 * d)
        top, low = list(range(teams // 2)), list(range(teams // 2, teams))
        if d >= n_days // 2:
            top, low = top[:-2] + low[:2], low[2:] + top[-2:]
        for league, group in (("PL", top), ("CH", low)):
            h, a = rng.choice(group, 2, replace=False)
            out.append(Game(league, day, f"t{h}", f"t{a}", int(rng.poisson(1.5)), int(rng.poisson(1.1))))
    return out


# Métricas

def test_metrics_by_hand():
    p = np.array([[0.5, 0.3, 0.2], [0.2, 0.2, 0.6]])
    y = np.array([0, 1])
    assert M.log_losses(p, y) == pytest.approx([-log(0.5), -log(0.2)])
    assert M.brier_scores(p, y) == pytest.approx([0.25 + 0.09 + 0.04, 0.04 + 0.64 + 0.36])
    # RPS: media de los cuadrados de las diferencias acumuladas.
    assert M.rps_scores(p, y) == pytest.approx([(0.25 + 0.04) / 2, (0.04 + 0.36) / 2])
    assert M.accuracy(p, y) == 0.5


def test_rps_rewards_being_closer():
    far, near = np.array([[0.1, 0.1, 0.8]]), np.array([[0.1, 0.8, 0.1]])
    y = np.array([0])
    assert M.rps_scores(near, y)[0] < M.rps_scores(far, y)[0]
    assert M.log_losses(near, y)[0] == M.log_losses(far, y)[0]


def test_ece_by_hand():
    # Los dos partidos están en el mismo grupo: se predice 0.7 y ocurre el 50% de las veces.
    p = np.array([[0.7, 0.3], [0.7, 0.3]])
    assert M.ece(p, np.array([0, 1])) == pytest.approx(0.2)
    # Grupos distintos: cada error se pondera por sus partidos.
    p = np.array([[0.9, 0.1], [0.6, 0.4]])
    assert M.ece(p, np.array([0, 0])) == pytest.approx((0.1 + 0.4) / 2)


@pytest.mark.parametrize("p", [
    [[0.5, 0.5, 0.5]], [[1.0, 0.0, 0.0]], [[float("nan"), 0.5, 0.5]], [[1.2, -0.1, -0.1]],
])
def test_invalid_probabilities_are_rejected(p):
    with pytest.raises(ValueError):
        M.log_losses(np.array(p), np.array([0]))


def sample(p: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    return (rng.random((len(p), 1)) > np.cumsum(p, axis=1)).sum(axis=1).clip(0, p.shape[1] - 1)


def test_temperature_recovers_a_known_value():
    rng = np.random.default_rng(3)
    true = rng.dirichlet([4, 3, 3], 60_000)
    y = sample(true, rng)
    # Si las probabilidades se vuelven más extremas con T = 1/1.5, la corrección es 1.5.
    extreme = M.apply_temperature(true, 1 / 1.5)
    t = M.fit_temperature(extreme, y, (0.5, 2.0))
    assert t == pytest.approx(1.5, abs=0.06)
    assert M.apply_temperature(extreme, 1.5) == pytest.approx(true)


def test_calibration_line_is_ideal_for_true_probabilities():
    rng = np.random.default_rng(4)
    p = rng.dirichlet([4, 3, 3], 60_000)
    for line in M.calibration_line(p, sample(p, rng)):
        assert line["intercept"] == pytest.approx(0, abs=0.06)
        assert line["slope"] == pytest.approx(1, abs=0.06)
    constant = np.tile([0.5, 0.5], (4, 1))
    assert M.calibration_line(constant, np.array([0, 1, 0, 1]))[0] == {"intercept": None, "slope": None}


def test_bootstrap_uses_whole_blocks():
    # Cada bloque suma cero, así que la media de cualquier remuestreo de bloques completos es cero.
    values = np.array([1.0, -1.0, 2.0, -2.0])
    means = M.bootstrap_means(values, ["a", "a", "b", "b"], 1200, 1)
    assert means.shape == (1200, 1) and np.abs(means).max() < 1e-12
    assert M.bootstrap_means(values, list("abcd"), 1200, 1).std() > 0.5


def test_bootstrap_is_reproducible_and_matches_the_standard_error():
    rng = np.random.default_rng(5)
    blocks = np.repeat(np.arange(400), 5)
    values = rng.normal(size=400)[blocks] + rng.normal(size=2000)
    a, b = (M.bootstrap_means(values, list(blocks), 3000, 7) for _ in range(2))
    assert np.array_equal(a, b)
    se = M.block_standard_error(values, list(blocks))
    assert a.std() == pytest.approx(se, rel=0.06)
    # Si se ignoran los bloques, el error parece menor de lo que es.
    assert se > 1.4 * values.std() / np.sqrt(len(values))
    low, high = M.interval(values, list(blocks), 3000, 7)
    assert low < values.mean() < high
    assert M.upper_bound(values, list(blocks), 3000, 7, 0.025) == pytest.approx(high)


def test_reality_check_accounts_for_many_attempts():
    rng = np.random.default_rng(6)
    blocks = list(np.repeat(np.arange(200), 5))
    noise = rng.normal(size=(1000, 36))
    best = noise[:, [int(noise.mean(axis=0).argmin())]]
    # La mejor de 36 opciones sin ventaja parece buena por sí sola, pero no al contar todos los intentos.
    assert M.reality_check(best, blocks, 2000, 1) < 0.05 < M.reality_check(noise, blocks, 2000, 1)
    noise[:, 0] -= 0.3
    assert M.reality_check(noise, blocks, 2000, 1) < 0.01


def test_reality_check_has_the_expected_error_rate():
    rng = np.random.default_rng(8)
    blocks = list(range(150))
    p = [M.reality_check(rng.normal(size=(150, 5)), blocks, 300, i) for i in range(200)]
    assert np.mean(np.array(p) <= 0.05) < 0.11


# Marcadores

def test_score_matrix_matches_poisson():
    m = S.score_matrix(np.array([1.4]), np.array([0.9]), 15)[0]
    for h, a in ((0, 0), (2, 1), (5, 3)):
        expected = exp(-1.4) * 1.4**h / factorial(h) * exp(-0.9) * 0.9**a / factorial(a)
        assert m[h, a] == pytest.approx(expected, rel=1e-9)
    assert S.poisson(np.array([2.3]), 8)[0] == pytest.approx(scipy_poisson.pmf(np.arange(9), 2.3))


def test_dixon_coles_by_hand_and_keeps_expected_goals():
    h, a, rho = 1.4, 0.9, -0.1
    m = S.score_matrix(np.array([h]), np.array([a]), 25, rho)[0]
    plain = S.score_matrix(np.array([h]), np.array([a]), 25)[0]
    assert m[0, 0] / plain[0, 0] == pytest.approx(1 + h * a * 0.1)
    assert m[0, 1] / plain[0, 1] == pytest.approx(1 - h * 0.1)
    assert m[1, 0] / plain[1, 0] == pytest.approx(1 - a * 0.1)
    assert m[1, 1] / plain[1, 1] == pytest.approx(1.1)
    assert m[2, 2] == pytest.approx(plain[2, 2])
    # La corrección no cambia los goles esperados de ningún equipo.
    assert (m.sum(axis=1) * np.arange(26)).sum() == pytest.approx(h)
    assert (m.sum(axis=0) * np.arange(26)).sum() == pytest.approx(a)
    with pytest.raises(ValueError):
        S.score_matrix(np.array([4.0]), np.array([3.0]), 15, 0.2)


def test_markets_by_hand():
    m = np.zeros((1, 4, 4))
    m[0, 0, 0], m[0, 1, 0], m[0, 2, 1], m[0, 1, 3] = 0.1, 0.2, 0.3, 0.4
    assert S.outcome_probabilities(m)[0] == pytest.approx([0.5, 0.1, 0.4])
    assert [S.over_probability(m, x)[0] for x in (0.5, 1.5, 2.5, 3.5)] == pytest.approx([0.9, 0.7, 0.7, 0.4])
    assert S.both_score_probability(m)[0] == pytest.approx(0.7)
    assert [S.handicap_probability(m, x)[0] for x in (-1.5, -0.5, 0.5, 1.5, 2.5)] == pytest.approx(
        [0.0, 0.5, 0.6, 0.6, 1.0])
    for f, line in ((S.over_probability, 2.0), (S.over_probability, 2.25), (S.handicap_probability, -1.0),
                    (S.handicap_probability, -0.25)):
        with pytest.raises(ValueError):
            f(m, line)


def test_adjustment_matches_both_markets_and_stays_coherent():
    rng = np.random.default_rng(9)
    n = 300
    base = S.score_matrix(rng.uniform(0.4, 3, n), rng.uniform(0.4, 3, n), 15, -0.05)
    p, over = rng.dirichlet([3, 3, 3], n).clip(0.02), rng.uniform(0.2, 0.8, n)
    p /= p.sum(axis=1, keepdims=True)
    m, ok = S.adjust(base, p, over)
    assert ok.all() and np.all(m >= 0)
    assert m.sum(axis=(1, 2)) == pytest.approx(np.ones(n))
    assert np.abs(S.outcome_probabilities(m) - p).max() < 1e-9
    assert np.abs(S.over_probability(m, 2.5) - over).max() < 1e-9
    # Los demás mercados también son coherentes con el 1X2 y entre sí.
    assert S.handicap_probability(m, -0.5) == pytest.approx(p[:, 0])
    assert S.handicap_probability(m, 0.5) == pytest.approx(p[:, 0] + p[:, 1])
    assert np.all(S.over_probability(m, 1.5) >= over) and np.all(over >= S.over_probability(m, 3.5))


def test_adjustment_makes_the_smallest_change():
    base = S.score_matrix(np.array([1.5]), np.array([1.1]), 5)
    p, over = np.array([[0.55, 0.2, 0.25]]), np.array([0.6])
    m, _ = S.adjust(base, p, over)

    def divergence(x):
        return float((x * np.log(x / base[0])).sum())

    # Cualquier otro cambio que conserve ambos mercados se aleja más de la matriz inicial.
    best = divergence(m[0])
    for a, b in (((1, 0), (2, 0)), ((3, 0), (2, 1)), ((0, 1), (0, 2)), ((0, 3), (1, 2))):
        for step in (1e-3, -1e-3):
            other = m[0].copy()
            other[a] += step
            other[b] -= step
            assert divergence(other) > best
    same, ok = S.adjust(base, S.outcome_probabilities(base), S.over_probability(base, 2.5))
    assert ok.all() and same == pytest.approx(base)


def test_impossible_targets_keep_the_original_matrix():
    base = S.score_matrix(np.full(4, 1.5), np.full(4, 1.1), 15)
    p = np.array([[0.5, 0.3, 0.2], [0.5, 0.5, 0.0], [0.5, 0.3, 0.3], [float("nan"), 0.5, 0.5]])
    m, ok = S.adjust(base, p, np.full(4, 0.5))
    assert list(ok) == [True, False, False, False]
    assert np.array_equal(m[1:], base[1:])
    _, ok = S.adjust(base[:1], p[:1], np.array([1.0]))
    assert not ok[0]


# Poisson y Dixon-Coles

def settings(half_life=365.0, team_sd=0.3, dixon_coles=True, **changes) -> G.GoalSettings:
    return replace(G.GoalSettings.create(P, half_life, team_sd, dixon_coles), **changes)


def test_goal_model_matches_an_independent_optimizer():
    """Escribe la fórmula del protocolo de otra forma y usa un optimizador general."""
    ms = games(60)
    cutoff = ms[-1].day
    s = settings(half_life=200, dixon_coles=False)
    fit = G.fit_goals(G.MatchTable(ms, P.pandemic), cutoff, s)
    teams = list(fit.teams)
    n = len(teams)

    share = {}
    for t in teams:
        w = [(0.5 ** ((cutoff - m.day).days / 200), m.league == "CH") for m in ms if t in (m.home, m.away)]
        share[t] = sum(x for x, c in w if c) / sum(x for x, _ in w)
        assert fit.share[fit.teams[t]] == pytest.approx(share[t])

    def loss(b):
        gap = b[4]
        attack = {t: b[5 + i] - gap * share[t] for i, t in enumerate(teams)}
        defense = {t: b[5 + n + i] - gap * share[t] for i, t in enumerate(teams)}
        value = 0.5 * (b[0] ** 2 + b[1] ** 2 + ((b[2] - 0.25) / 0.2) ** 2 + (b[3] / 0.15) ** 2
                       + ((gap - 0.2) / 0.1) ** 2 + (b[5:] ** 2).sum() / 0.3**2)
        for m in ms:
            w = 0.5 ** ((cutoff - m.day).days / 200)
            league = b[0] if m.league == "PL" else b[1]
            eh = league + b[2] + attack[m.home] - defense[m.away]
            ea = league + attack[m.away] - defense[m.home]
            value -= w * (m.home_goals * eh - exp(eh) + m.away_goals * ea - exp(ea))
        return value

    r = minimize(loss, np.zeros(5 + 2 * n), method="BFGS", options={"gtol": 1e-5})
    assert fit.beta == pytest.approx(r.x, abs=2e-4)
    assert loss(fit.beta) <= r.fun + 1e-8


def test_only_the_window_is_used():
    ms = games(120)
    cutoff = ms[-1].day
    s = settings(half_life=30)
    fit = G.fit_goals(G.MatchTable(ms, P.pandemic), cutoff, s)
    recent = [m for m in ms if (cutoff - m.day).days <= 150]
    other = G.fit_goals(G.MatchTable(recent, P.pandemic), cutoff, s)
    assert list(fit.teams) == list(other.teams) and fit.beta == pytest.approx(other.beta, abs=1e-9)
    with pytest.raises(G.FitError):
        G.fit_goals(G.MatchTable(ms, P.pandemic), ms[0].day - timedelta(days=1), s)


def test_unknown_and_promoted_teams_are_weaker_by_the_league_gap():
    ms = games(60)
    fit = G.fit_goals(G.MatchTable(ms, P.pandemic), ms[-1].day, settings())
    zero = replace(fit, beta=fit.beta * (np.arange(len(fit.beta)) < G.FIRST_TEAM), teams={"x": 0},
                   share=np.array([0.0]))
    zero = replace(zero, beta=np.concatenate([fit.beta[:5], [0.0, 0.0]]))
    home, away = zero.rates("x", "nuevo", False)
    gap = fit.beta[G.GAP]
    assert home == pytest.approx(exp(fit.beta[G.PL] + fit.beta[G.HOME] + gap))
    assert away == pytest.approx(exp(fit.beta[G.PL] - gap))


def test_rho_recovers_the_direction_and_stays_in_range():
    rng = np.random.default_rng(10)
    for rho in (-0.12, 0.08):
        m = S.score_matrix(np.array([1.4]), np.array([1.1]), 10, rho)[0]
        cells = rng.choice(m.size, 60_000, p=m.ravel())
        g = np.stack(np.unravel_index(cells, m.shape), axis=1).astype(float)
        n = len(g)
        found = G._fit_rho(np.full(n, 1.4), np.full(n, 1.1), g, np.ones(n), (-0.2, 0.2))
        assert found == pytest.approx(rho, abs=0.02)
    # Con muchos goles esperados, algunos valores de rho no son válidos.
    found = G._fit_rho(np.array([4.0, 1.0]), np.array([3.0, 1.0]), np.array([[4.0, 3.0], [1.0, 0.0]]),
                       np.ones(2), (-0.2, 0.2))
    assert found < 1 / 12


def test_goal_model_does_not_use_the_future():
    ms = games(80)
    cutoff = ms[100].day
    s = settings()
    before = G.fit_goals(G.MatchTable(ms, P.pandemic), cutoff, s)

    def fit(changed):
        f = G.fit_goals(G.MatchTable(changed, P.pandemic), cutoff, s)
        return f.predict("t0", "t1", cutoff + timedelta(days=2))[0]

    expected = before.predict("t0", "t1", cutoff + timedelta(days=2))[0]
    future = [replace(m, home_goals=9) if m.day > cutoff else m for m in ms]
    assert np.array_equal(fit(future), expected)
    assert np.array_equal(fit([m for m in ms if m.day <= cutoff]), expected)
    past = [replace(m, home_goals=9) if m.day == cutoff else m for m in ms]
    assert not np.array_equal(fit(past), expected)


def pandemic_games(n: int, home: float) -> list[Game]:
    """Partidos normales con ventaja local y partidos de la pandemia con `home` goles del local."""
    rng = np.random.default_rng(11)
    out = []
    for i in range(400 + n):
        day = date(2019, 8, 1) + timedelta(days=i % 200) if i < 400 else date(2020, 7, 1) + timedelta(days=i % 60)
        h, a = rng.choice(8, 2, replace=False)
        rate = 1.8 if i < 400 else home
        out.append(Game("PL", day, f"t{h}", f"t{a}", int(rng.poisson(rate)), int(rng.poisson(1.1))))
    return out


def test_pandemic_effect_needs_200_matches():
    cutoff, day = date(2020, 9, 10), date(2020, 9, 12)
    few = G.fit_goals(G.MatchTable(pandemic_games(199, 1.4), P.pandemic), cutoff, settings())
    enough = G.fit_goals(G.MatchTable(pandemic_games(200, 1.4), P.pandemic), cutoff, settings())
    assert not few.pandemic_used and few.beta[G.PANDEMIC] == pytest.approx(0)
    assert enough.pandemic_used and enough.beta[G.PANDEMIC] < 0
    # Fuera del periodo, el efecto no se aplica.
    assert enough.predict("t0", "t1", date(2021, 6, 1))[1] == enough.rates("t0", "t1", False)
    assert day <= P.pandemic[1]


def test_large_pandemic_effect_uses_the_general_home_advantage():
    cutoff, day = date(2020, 9, 10), date(2020, 9, 12)
    table = G.MatchTable(pandemic_games(400, 0.6), P.pandemic)
    limited = G.fit_goals(table, cutoff, settings())
    free = G.fit_goals(table, cutoff, settings(max_special_effect=1.0))
    assert limited.predict("t0", "t1", day)[1] == limited.rates("t0", "t1", False)
    assert free.predict("t0", "t1", day)[1] == free.rates("t0", "t1", True)


# Modelo bayesiano

def bayes(yearly_sd=0.15, **changes) -> BayesSettings:
    return replace(BayesSettings.create(P, yearly_sd), **changes)


def test_bayes_update_matches_an_independent_calculation():
    """Compara la moda y la covarianza con la fórmula completa, que invierte la covarianza previa."""
    model = BayesModel(bayes())
    days = group_days(games(12, teams=6))
    for day, ms in days[:-1]:
        model.update_day(day, ms)
    day, ms = days[-1]
    model._advance(day)
    for m in ms:
        for t in (m.home, m.away):
            model._add(t, m.league == "CH")
    prior, cov = model.mean.copy(), model.cov.copy()
    x = np.array([r for m in ms for r in model._rows(m.home, m.away, int(m.league == "CH"), False)])
    y = np.array([g for m in ms for g in (m.home_goals, m.away_goals)], dtype=float)
    model._laplace(x, y)
    precision = np.linalg.inv(cov)
    rate = np.exp(x @ model.mean)
    # En la moda, el gradiente es cero.
    assert np.abs(x.T @ (y - rate) - precision @ (model.mean - prior)).max() < 1e-6
    expected = np.linalg.inv(precision + x.T @ (rate[:, None] * x))
    assert model.cov == pytest.approx(expected, abs=1e-8)
    assert np.linalg.eigvalsh(model.cov).min() > 0


def test_bayes_prior_prediction_by_hand():
    s = bayes()
    model = BayesModel(s)
    model.update_day(date(2010, 8, 1), [Game("PL", date(2010, 8, 1), "a", "b", 1, 1)])
    p = model.predict("nuevo1", "nuevo2", date(2010, 8, 8))
    # Dos equipos nuevos: la diferencia entre ligas se cancela y solo queda la varianza inicial de cada uno.
    assert p.mean == pytest.approx([model.mean[PL] + model.mean[HOME], model.mean[PL]])
    x = np.zeros((2, len(model.mean)))
    x[:, PL] = 1
    x[0, HOME] = 1
    assert p.covariance == pytest.approx(x @ model.cov @ x.T + 2 * s.initial_sd**2 * np.eye(2))
    known = model.predict("a", "nuevo1", date(2010, 8, 8))
    assert known.mean[0] - known.mean[1] > p.mean[0] - p.mean[1]
    assert model.mean[GAP] == pytest.approx(0.2)


def test_bayes_prediction_matches_a_simulation():
    model = BayesModel(bayes())
    for day, ms in group_days(games(30)):
        model.update_day(day, ms)
    p = model.predict("t0", "t1", model.day + timedelta(days=5))
    rng = np.random.default_rng(12)
    rates = np.exp(rng.multivariate_normal(p.mean, p.covariance, 400_000))
    h, a = rng.poisson(rates[:, 0]), rng.poisson(rates[:, 1])
    simulated = [np.mean(h > a), np.mean(h == a), np.mean(h < a)]
    assert S.outcome_probabilities(p.matrix[None])[0] == pytest.approx(simulated, abs=0.004)


def test_uncertainty_grows_with_time():
    model = BayesModel(bayes())
    for day, ms in group_days(games(30)):
        model.update_day(day, ms)
    near = model.predict("t0", "t1", model.day + timedelta(days=2))
    far = model.predict("t0", "t1", model.day + timedelta(days=367))
    assert far.mean == pytest.approx(near.mean)
    # Cada tasa depende de dos valores que cambian.
    assert far.covariance[0, 0] - near.covariance[0, 0] == pytest.approx(2 * 0.15**2 * 365 / 365)
    assert far.covariance[0, 1] == pytest.approx(near.covariance[0, 1])


def test_bayes_days_must_be_in_order_and_prediction_changes_nothing():
    model = BayesModel(bayes())
    ms = group_days(games(5))
    model.update_day(*ms[1])
    for day, group in (ms[0], ms[1]):
        with pytest.raises(ValueError):
            model.update_day(day, group)
    with pytest.raises(ValueError):
        model.predict("t0", "t1", ms[1][0])
    with pytest.raises(ValueError):
        model.update_day(ms[2][0], ms[3][1])
    before = (model.mean.copy(), model.cov.copy(), dict(model.teams))
    model.predict("t0", "otro", ms[2][0])
    assert np.array_equal(before[0], model.mean) and np.array_equal(before[1], model.cov)
    assert before[2] == model.teams


def test_bayes_pandemic_effect_uses_only_previous_days():
    model = BayesModel(bayes(min_pandemic=2))
    first = date(2020, 6, 17)
    model.update_day(first, [Game("PL", first, "a", "b", 0, 3), Game("PL", first, "c", "d", 0, 3)])
    assert model.mean[3] == 0         # Ese día todavía no había 2 partidos anteriores
    second = first + timedelta(days=1)
    model.update_day(second, [Game("PL", second, "a", "c", 0, 3)])
    assert model.mean[3] < 0


# Variables

TEAMS = {2009: {"a", "b", "c"}, 2010: {"a", "b", "d"}}


def small() -> list[Game]:
    d = date(2010, 9, 1)
    return [
        Game("PL", d, "a", "b", 2, 0),                          # a: 3 puntos, +2, en casa
        Game("PL", d + timedelta(days=5), "b", "a", 1, 1),      # a: 1 punto, 0, fuera
        Game("PL", d + timedelta(days=12), "a", "d", 0, 1),     # a: 0 puntos, −1, en casa
        Game("PL", d + timedelta(days=18), "d", "a", 5, 0),     # D−1: no se puede usar
    ]


def builder(ms=None, appointments=()) -> FeatureBuilder:
    return FeatureBuilder(P, ms or small(), TEAMS, appointments)


def row(b: FeatureBuilder, f: Fixture) -> dict[str, float]:
    return dict(zip(b.names, b.build([f])[0][0]))


F = Fixture(2010, date(2010, 9, 20), "a", "d")        # D−2 es el 18 de septiembre


def test_features_by_hand():
    r = row(builder(), F)
    # 3 partidos, más 3 para acercar el promedio a cero.
    assert r["home_points"] == pytest.approx(4 / 6)
    assert r["home_goal_difference"] == pytest.approx(1 / 6)
    assert r["home_goal_difference_at_home"] == pytest.approx(1 / 5)
    assert r["away_points"] == pytest.approx(3 / 4)
    assert r["away_goal_difference_away"] == pytest.approx(1 / 4)
    assert r["home_rest"] == 7 and r["away_rest"] == 7       # Último partido permitido: 13 de septiembre
    assert r["home_matches_14_days"] == 2 and r["away_matches_14_days"] == 1
    assert r["home_promoted"] == 0 and r["away_promoted"] == 1


def test_rest_is_capped_and_uses_the_maximum_without_matches():
    r = row(builder(), Fixture(2010, date(2010, 12, 1), "a", "c"))
    assert r["home_rest"] == 14 and r["away_rest"] == 14
    assert r["away_points"] == 0 and r["away_matches_14_days"] == 0


@pytest.mark.parametrize("appointed, expected", [
    (date(2010, 9, 18), 1),      # D−2
    (date(2010, 9, 19), 0),      # D−1: todavía no se puede usar
    (date(2010, 7, 22), 1),      # 60 días antes
    (date(2010, 7, 21), 0),      # 61 días antes
])
def test_new_manager_limits(appointed, expected):
    r = row(builder(appointments=[Appointment("a", appointed)]), F)
    assert r["home_new_manager"] == expected and r["away_new_manager"] == 0


def test_features_do_not_use_the_future():
    ms = games(120)
    teams = {y: {f"t{i}" for i in range(10)} for y in (2009, 2010, 2011)}
    day = ms[160].day + timedelta(days=2)
    f = Fixture(2010, day, "t0", "t1")

    def build(changed, appointments=()):
        x, m = FeatureBuilder(P, changed, teams, appointments).build([f])
        return x, m

    x, m = build(ms)
    future = [replace(g, home_goals=9) if g.day > day - timedelta(days=2) else g for g in ms]
    assert all(np.array_equal(a, b) for a, b in zip(build(future), (x, m)))
    late = [Appointment("t0", day - timedelta(days=1)), Appointment("t1", day)]
    assert np.array_equal(build(ms, late)[0], x)
    past = [replace(g, home_goals=9) if g.day == day - timedelta(days=2) else g for g in ms]
    assert not np.array_equal(build(past)[0], x)
    assert not np.array_equal(build(past)[1], m)


def test_incremental_elo_matches_the_full_calculation():
    ms = games(60)
    params = EloParams(k=30)
    cutoffs = [ms[0].day - timedelta(days=1), ms[30].day, ms[30].day + timedelta(days=1), ms[80].day, ms[-1].day]
    out = elo_by_cutoff(ms, cutoffs, params)
    for c in cutoffs:
        full = elo_ratings(ms, c, params)
        assert out[c].keys() == full.keys()
        assert all(out[c][t] == pytest.approx(full[t], abs=1e-9) for t in full)
    assert elo_difference({"a": 1500.0}, "a", "nuevo", EloParams()) == 1500 + 65 - 1350


def test_history_includes_the_cutoff_day_only_until_then():
    h = TeamHistory(small())
    assert len(h.until("a", date(2010, 9, 13))) == 3
    assert len(h.until("a", date(2010, 9, 12))) == 2
    assert h.until("otro", date(2030, 1, 1)) == []


# Clasificadores

def training(n: int = 3000, effect: float = 0.0, cases: int = 600):
    rng = np.random.default_rng(13)
    x = np.stack([rng.normal(size=n), (np.arange(n) < cases).astype(float), np.ones(n)], axis=1)
    z = np.stack([0.6 * x[:, 0] + effect * x[:, 1], np.zeros(n), -0.6 * x[:, 0]], axis=1)
    p = np.exp(z) / np.exp(z).sum(axis=1, keepdims=True)
    return x, sample(p, rng)


NAMES = ["strength", "flag", "constant"]
LOGISTIC = make_factory(P, {"family": "logistic", "c": 1.0})


def fit(x, y, factory=LOGISTIC):
    return train(factory, x, y, NAMES, ["flag"], min_cases=200, max_effect=0.05)


def test_constant_columns_are_removed_and_small_flags_need_200_cases():
    x, y = training(cases=199)
    assert fit(x, y).removed == ("flag", "constant")
    x, y = training(cases=200)
    assert "constant" in fit(x, y).removed


def test_flag_with_a_large_effect_is_removed():
    x, y = training(effect=1.5)
    t = fit(x, y)
    assert "flag" in t.removed
    changed = x.copy()
    changed[:, 1] = 1 - changed[:, 1]
    assert np.array_equal(t.predict(x), t.predict(changed))
    # Con muchos casos, el azar ya no parece un efecto de más de 5 puntos.
    x, y = training(n=40_000, effect=0.0, cases=15_000)
    assert "flag" not in fit(x, y).removed


@pytest.mark.parametrize("configuration", [
    {"family": "logistic", "c": 0.1}, {"family": "elo"}, {"family": "naive_bayes"}, {"family": "boosting", "leaves": 4},
])
def test_classifiers_give_valid_reproducible_probabilities(configuration):
    x, y = training()
    factory = make_factory(P, configuration)
    a, b = fit(x, y, factory).predict(x), fit(x, y, factory).predict(x)
    M.check_probabilities(a)
    assert np.array_equal(a, b)
    # Las tres columnas están en el orden local, empate y visitante.
    strong = a[x[:, 0] > 1].mean(axis=0)
    assert strong[0] > strong[2]


def test_prediction_does_not_depend_on_other_matches():
    x, y = training()
    for c in ({"family": "logistic", "c": 0.1}, {"family": "boosting", "leaves": 4}):
        t = fit(x, y, make_factory(P, c))
        assert t.predict(x[:50])[0] == pytest.approx(t.predict(x[:1])[0], abs=1e-12)


def test_training_needs_all_three_results():
    x, y = training()
    with pytest.raises(ValueError):
        fit(x, np.minimum(y, 1))
