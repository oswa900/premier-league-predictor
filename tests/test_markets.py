"""Margen de las cuotas y liquidación. Compara los cálculos con ejemplos hechos a mano."""

from __future__ import annotations

import math

import numpy as np
import pytest

from plp.markets.margin import METHODS, OddsError, booksum, power, proportional, shin
from plp.markets.settlement import (
    LineError, Settlement, expected, fair_odds, halves, minimum_odds, safe_value, settle,
)
from plp.models.scores import handicap_probability, outcome_probabilities, over_probability, score_matrix


# Margen

@pytest.mark.parametrize("name", METHODS)
@pytest.mark.parametrize("odds", [(1.9, 1.9), (2.1, 3.4, 3.6), (1.08, 11.0, 29.0), (1.5, 4.5, 7.0)])
def test_every_method_gives_valid_ordered_probabilities(name, odds):
    p = METHODS[name](odds)
    assert sum(p) == pytest.approx(1, abs=1e-12) and min(p) > 0
    assert sorted(range(len(p)), key=lambda i: odds[i]) == sorted(range(len(p)), key=lambda i: -p[i])


@pytest.mark.parametrize("name", METHODS)
def test_odds_without_margin_do_not_change(name):
    assert METHODS[name]((2.0, 4.0, 4.0)) == pytest.approx([0.5, 0.25, 0.25])


def test_proportional_and_power_by_hand():
    assert booksum((1.8, 2.0)) == pytest.approx(1 / 1.8 + 0.5)
    assert proportional((1.6, 2.4)) == pytest.approx([0.6, 0.4])
    # Estas cuotas salen de elevar 0.6, 0.3 y 0.1 a 0.9. El método debe recuperar los valores iniciales.
    true = (0.6, 0.3, 0.1)
    assert power([1 / p**0.9 for p in true]) == pytest.approx(true)


def test_shin_recovers_the_original_probabilities():
    # Shin: probabilidad implícita = raíz((z·p + (1 − z)·p²) · suma), con suma = (Σ raíz(z·p + (1 − z)·p²))².
    true, z = (0.6, 0.3, 0.1), 0.03
    roots = [math.sqrt(z * p + (1 - z) * p * p) for p in true]
    odds = [1 / (r * sum(roots)) for r in roots]
    assert booksum(odds) > 1
    assert shin(odds) == pytest.approx(true, abs=1e-9)


def test_power_also_works_below_one_but_shin_does_not():
    odds = (2.05, 2.05)
    assert booksum(odds) < 1 and power(odds) == pytest.approx([0.5, 0.5])
    with pytest.raises(OddsError):
        shin(odds)


def test_power_and_shin_reduce_longshots_more():
    odds = (1.2, 6.5, 13.0)
    assert power(odds)[2] < proportional(odds)[2] and shin(odds)[2] < proportional(odds)[2]


@pytest.mark.parametrize("odds", [(1.0, 2.0), (0.0, 2.0), (-2.0, 2.0), (float("nan"), 2.0), (float("inf"), 2.0), (2.0,)])
def test_invalid_odds_are_rejected(odds):
    for method in METHODS.values():
        with pytest.raises(OddsError):
            method(odds)


# Liquidación

WIN, PUSH, LOSE = Settlement(1, 0, 0), Settlement(0, 1, 0), Settlement(0, 0, 1)
HALF_WIN, HALF_LOSE = Settlement(0.5, 0.5, 0), Settlement(0, 0.5, 0.5)


def test_quarter_lines_are_split():
    assert halves(-0.25) == [-0.5, 0.0] and halves(0.75) == [0.5, 1.0] and halves(2.25) == [2.0, 2.5]
    assert halves(1.0) == [1.0] and halves(-1.5) == [-1.5]
    for line in (0.1, 2.3, 0.125):
        with pytest.raises(LineError):
            halves(line)


@pytest.mark.parametrize("line, by_difference", [
    # Resultado del local si pierde por 1, empata, gana por 1 o gana por 2.
    (0.0, (LOSE, PUSH, WIN, WIN)),
    (-0.25, (LOSE, HALF_LOSE, WIN, WIN)),
    (0.25, (LOSE, HALF_WIN, WIN, WIN)),
    (-0.5, (LOSE, LOSE, WIN, WIN)),
    (0.5, (LOSE, WIN, WIN, WIN)),
    (-0.75, (LOSE, LOSE, HALF_WIN, WIN)),
    (0.75, (HALF_LOSE, WIN, WIN, WIN)),
    (-1.0, (LOSE, LOSE, PUSH, WIN)),
    (1.0, (PUSH, WIN, WIN, WIN)),
    (-1.25, (LOSE, LOSE, HALF_LOSE, WIN)),
    (-1.5, (LOSE, LOSE, LOSE, WIN)),
])
def test_handicap_by_hand(line, by_difference):
    for (h, a), result in zip(((0, 1), (1, 1), (2, 1), (3, 1)), by_difference):
        assert settle("spreads", "home", line, h, a) == result
        # El visitante con la línea contraria siempre obtiene el resultado opuesto.
        other = settle("spreads", "away", -line, h, a)
        assert (other.won, other.returned, other.lost) == (result.lost, result.returned, result.won)
        # Si se intercambian los equipos, la liquidación es la misma.
        assert settle("spreads", "away", line, a, h) == result


@pytest.mark.parametrize("line, by_total", [
    # Resultado de "más" con 1, 2, 3 y 4 goles.
    (2.0, (LOSE, PUSH, WIN, WIN)),
    (2.25, (LOSE, HALF_LOSE, WIN, WIN)),
    (2.5, (LOSE, LOSE, WIN, WIN)),
    (2.75, (LOSE, LOSE, HALF_WIN, WIN)),
    (3.0, (LOSE, LOSE, PUSH, WIN)),
])
def test_totals_by_hand(line, by_total):
    for goals, result in zip((1, 2, 3, 4), by_total):
        assert settle("totals", "over", line, goals, 0) == result
        under = settle("totals", "under", line, 0, goals)
        assert (under.won, under.returned, under.lost) == (result.lost, result.returned, result.won)


def test_outcome_and_profit():
    assert settle("h2h", "home", None, 2, 1) == WIN and settle("h2h", "draw", None, 1, 1) == WIN
    assert settle("h2h", "away", None, 2, 1) == LOSE
    assert [s.profit(1.9) for s in (WIN, HALF_WIN, PUSH, HALF_LOSE, LOSE)] == pytest.approx(
        [0.9, 0.45, 0, -0.5, -1])


@pytest.mark.parametrize("args", [
    ("h2h", "otro", None), ("h2h", "home", 0.5), ("totals", "over", None), ("totals", "home", 2.5),
    ("spreads", "draw", 0.5), ("spreads", "home", 0.3), ("otro", "home", None),
])
def test_invalid_bets_are_rejected(args):
    with pytest.raises(LineError):
        settle(*args, 1, 0)
    with pytest.raises(LineError):
        settle("h2h", "home", None, -1, 0)


# Valor

@pytest.fixture
def matrix():
    return score_matrix(np.array([1.6]), np.array([1.1]), 15, -0.05)


def test_expected_settlement_matches_the_matrix(matrix):
    m = matrix[0]
    p = outcome_probabilities(matrix)[0]
    for k, side in enumerate(("home", "draw", "away")):
        assert expected(m, "h2h", side, None).won == pytest.approx(p[k])
    assert expected(m, "totals", "over", 2.5).won == pytest.approx(over_probability(matrix, 2.5)[0])
    for line in (-1.5, -0.5, 0.5):
        assert expected(m, "spreads", "home", line).won == pytest.approx(handicap_probability(matrix, line)[0])
    s = expected(m, "spreads", "home", 0.0)
    assert (s.won, s.returned, s.lost) == pytest.approx(tuple(p))
    # −0.25 es el promedio de 0 y −0.5.
    q, a, b = (expected(m, "spreads", "home", x) for x in (-0.25, 0.0, -0.5))
    assert (q.won, q.returned, q.lost) == pytest.approx(
        ((a.won + b.won) / 2, (a.returned + b.returned) / 2, (a.lost + b.lost) / 2))
    with pytest.raises(LineError):
        expected(m * 0.9, "h2h", "home", None)


@pytest.mark.parametrize("bet", [
    ("h2h", "home", None), ("totals", "over", 2.5), ("totals", "under", 3.0), ("spreads", "home", -0.25),
    ("spreads", "away", 0.75), ("spreads", "home", 0.0),
])
def test_fair_and_minimum_odds_are_consistent(matrix, bet):
    s = expected(matrix[0], *bet)
    assert s.won + s.returned + s.lost == pytest.approx(1)
    assert s.profit(fair_odds(s)) == pytest.approx(0)
    least = minimum_odds(s, 0.98, 0.03)
    assert safe_value(s, least, 0.98) == pytest.approx(0.03)
    assert least > fair_odds(s)
    assert safe_value(s, 2.0, 1.0) == pytest.approx(s.profit(2.0))


def test_protocol_formula_without_pushes():
    s = Settlement(0.55, 0.0, 0.45)
    assert fair_odds(s) == pytest.approx(1 / 0.55)
    assert safe_value(s, 2.0, 0.98) == pytest.approx(0.55 * 2 * 0.98 - 1)
    assert minimum_odds(s, 0.98, 0.03) == pytest.approx(1.03 / (0.98 * 0.55))


def test_impossible_bet_has_no_fair_odds():
    assert fair_odds(LOSE) is None and minimum_odds(LOSE, 0.98, 0.03) is None
    assert fair_odds(PUSH) is None
