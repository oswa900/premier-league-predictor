"""Lectura de cuotas y probabilidades del mercado. Todos los datos son inventados."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from plp.data.teams import Team, Teams
from plp.evaluation import protocol
from plp.markets.margin import power, proportional
from plp.markets.odds import CaptureError, consensus, implied_by_outcomes, parse_capture
from plp.markets.settlement import settle

RULES = protocol.load()["live"]
NOW = datetime(2026, 12, 4, 17, 30, tzinfo=timezone.utc)
TEAMS = Teams([Team("a", "A", "AAA"), Team("b", "B", "BBB")],
              [("the-odds-api", "Alfa", "a", None, None), ("the-odds-api", "Beta", "b", None, None)])


def market(key: str, outcomes: list[tuple], age: float = 1) -> dict:
    return {
        "key": key, "last_update": (NOW - timedelta(minutes=age)).isoformat().replace("+00:00", "Z"),
        "outcomes": [{"name": o[0], "price": o[1], **({"point": o[2]} if len(o) > 2 else {})} for o in outcomes],
    }


def h2h(home=2.0, draw=3.5, away=3.9, **k) -> dict:
    return market("h2h", [("Beta", away), ("Alfa", home), ("Draw", draw)], **k)


def totals(over=1.9, under=1.95, line=2.5, **k) -> dict:
    return market("totals", [("Over", over, line), ("Under", under, line)], **k)


def spreads(line=-0.5, home=1.95, away=1.9, **k) -> dict:
    return market("spreads", [("Alfa", home, line), ("Beta", away, -line)], **k)


def event(*books: list[dict], **changes) -> dict:
    return {"id": "x", "commence_time": "2026-12-05T15:00:00Z", "home_team": "Alfa", "away_team": "Beta",
            "bookmakers": [{"key": f"casa{i}", "markets": m} for i, m in enumerate(books)], **changes}


def parse(*events: dict):
    return parse_capture(json.dumps(events).encode(), NOW, TEAMS, RULES)


def one(*markets: dict):
    """Una casa con esos mercados."""
    return parse(event(list(markets)))[0]


def test_reads_every_market_by_name_not_by_order():
    m = one(h2h(), totals(), spreads(line=-0.75))
    assert (m.home, m.away, m.day) == ("a", "b", "2026-12-05")
    found = {q.market: (q.line, q.prices) for q in m.quotes}
    assert found == {"h2h": (None, (2.0, 3.5, 3.9)), "totals": (2.5, (1.9, 1.95)), "spreads": (-0.75, (1.95, 1.9))}
    assert not m.rejected


def test_lay_odds_are_never_used():
    lay = {**h2h(1.5, 1.5, 1.5), "key": "h2h_lay"}
    m = one(h2h(), lay)
    assert len(m.quotes) == 1 and m.quotes[0].prices == (2.0, 3.5, 3.9)
    assert m.rejected == {"mercado h2h_lay": 1}


@pytest.mark.parametrize("bad, reason", [
    (h2h(1.04, 1.01, 1.04), "margen imposible"),
    (h2h(5.0, 5.0, 5.0), "margen imposible"),
    (h2h(1.0, 3.5, 3.9), "cuota imposible"),
    (h2h(0, 3.5, 3.9), "cuota imposible"),
    (h2h(age=30.1), "cuota antigua"),
    (h2h(age=-1.1), "hora futura"),
    (market("h2h", [("Alfa", 2.0), ("Beta", 2.0)]), "incompleta o no válida"),
    (market("h2h", [("Alfa", 2.0), ("Alfa", 2.1), ("Draw", 3.5), ("Beta", 3.9)]), "incompleta o no válida"),
    (market("h2h", [("Otro", 2.0), ("Draw", 3.5), ("Beta", 3.9)]), "incompleta o no válida"),
    (market("h2h", [("Alfa", "2.0"), ("Draw", 3.5), ("Beta", 3.9)]), "incompleta o no válida"),
    (market("totals", [("Over", 1.9, 2.5), ("Under", 1.9, 3.5)]), "incompleta o no válida"),
    (market("totals", [("Over", 1.9), ("Under", 1.9)]), "incompleta o no válida"),
    (market("spreads", [("Alfa", 1.9, -0.5), ("Beta", 1.9, -0.5)]), "incompleta o no válida"),
    (spreads(line=-0.3), "incompleta o no válida"),
    ({**h2h(), "last_update": None}, "incompleta o no válida"),
    ({**h2h(), "last_update": "2026-12-04T17:29:00"}, "incompleta o no válida"),
])
def test_invalid_quotes_are_rejected_with_a_reason(bad, reason):
    m = one(bad)
    assert m.quotes == [] and m.rejected == {reason: 1}


def test_age_limits_are_exact():
    assert len(one(h2h(age=30)).quotes) == 1
    assert len(one(h2h(age=-1)).quotes) == 1      # Pequeña diferencia entre relojes


def test_repeated_quotes_are_not_guessed():
    m = one(h2h(), h2h(2.1))
    assert m.quotes == [] and m.rejected == {"repetida": 2}
    # Dos líneas distintas de la misma casa no son una repetición.
    assert len(one(totals(), totals(2.6, 1.5, 3.5)).quotes) == 2


def test_zero_line_has_one_representation():
    m = parse(event([spreads(line=0.0)], [spreads(line=-0.0)], [spreads(line=0)]))[0]
    c = consensus(m, "spreads", RULES)
    assert c.line == 0 and len(c.books) == 3 and str(c.line) == "0.0"


@pytest.mark.parametrize("body", [b"x", b"{}", b'[{"id": "x"}]', b"[1]"])
def test_unexpected_responses_are_errors(body):
    with pytest.raises(CaptureError):
        parse_capture(body, NOW, TEAMS, RULES)


def test_unknown_teams_and_repeated_matches_stop_the_capture():
    with pytest.raises(CaptureError, match="Alfa FC"):
        parse(event(home_team="Alfa FC"))
    with pytest.raises(CaptureError, match="repetido"):
        parse(event(), event(id="y"))
    with pytest.raises(CaptureError, match="repetido"):
        parse(event(away_team="Alfa"))
    with pytest.raises(CaptureError):
        parse(event(commence_time="2026-12-05T15:00:00"))


def test_london_date_can_differ_from_utc():
    assert parse(event(commence_time="2026-08-22T23:30:00Z"))[0].day == "2026-08-23"
    assert parse(event(commence_time="2026-12-05T23:30:00Z"))[0].day == "2026-12-05"


# Mercado

def books(*prices) -> list[list[dict]]:
    return [[h2h(*p)] for p in prices]


def test_consensus_removes_each_margin_then_uses_the_median():
    prices = [(2.0, 3.5, 3.9), (2.1, 3.4, 3.8), (1.95, 3.6, 4.0), (2.05, 3.5, 3.7), (1.5, 4.5, 7.0)]
    c = consensus(parse(event(*books(*prices)))[0], "h2h", RULES)
    fair = [power(p) for p in prices]
    middle = [sorted(f[k] for f in fair)[2] for k in range(3)]
    assert c.probabilities == pytest.approx([x / sum(middle) for x in middle])
    assert sum(c.probabilities) == pytest.approx(1) and len(c.books) == 5
    other = consensus(parse(event(*books(*prices)))[0], "h2h", RULES, method="proportional")
    fair = [proportional(p) for p in prices]
    middle = [sorted(f[k] for f in fair)[2] for k in range(3)]
    assert other.probabilities == pytest.approx([x / sum(middle) for x in middle])


def test_minimum_number_of_books():
    price = (2.0, 3.5, 3.9)
    assert consensus(parse(event(*books(*[price] * 4)))[0], "h2h", RULES) is None
    assert consensus(parse(event(*books(*[price] * 5)))[0], "h2h", RULES) is not None
    # Las casas con cuotas antiguas no cuentan.
    m = parse(event(*books(*[price] * 4), [h2h(age=45)]))[0]
    assert consensus(m, "h2h", RULES) is None
    assert consensus(parse(event([totals()], [totals()]))[0], "totals", RULES) is None
    assert consensus(parse(event(*[[totals()]] * 3))[0], "totals", RULES).line == 2.5


def test_only_the_2_5_goal_line_is_used():
    m = parse(event(*[[totals(line=3.0)]] * 10))[0]
    assert consensus(m, "totals", RULES) is None


def lines(*values) -> object:
    return consensus(parse(event(*[[spreads(*v)] for v in values]))[0], "spreads", RULES)


def test_main_handicap_line_follows_the_protocol():
    # La línea con más casas gana, aunque otra esté más cerca de 50/50.
    c = lines(*[(-1.0, 1.7, 2.2)] * 4, *[(-0.5, 1.95, 1.95)] * 3)
    assert c.line == -1.0 and not c.settles_without_push
    # Con las mismas casas, gana la más cercana a 50/50.
    assert lines(*[(-1.0, 1.7, 2.2)] * 3, *[(-0.5, 1.95, 1.95)] * 3).line == -0.5
    # Si continúa el empate, gana la menor línea del local.
    c = lines(*[(0.5, 1.9, 1.9)] * 3, *[(-0.5, 1.9, 1.9)] * 3)
    assert c.line == -0.5 and c.settles_without_push
    assert lines(*[(-0.5, 1.9, 1.9)] * 2, *[(-1.0, 1.9, 1.9)] * 2) is None


def test_oldest_quote_is_reported():
    m = parse(event(*[[totals(age=a)] for a in (1, 20, 5)]))[0]
    assert consensus(m, "totals", RULES).oldest == NOW - timedelta(minutes=20)


@pytest.mark.parametrize("line", [-0.5, -0.25, 0.0, 0.25, 0.5])
def test_implied_handicap_matches_the_settlement(line):
    """En estas líneas, el 1X2 basta para calcular la parte ganada y la perdida."""
    outcomes = (0.45, 0.27, 0.28)
    won = lost = 0.0
    for p, score in zip(outcomes, ((1, 0), (1, 1), (0, 1))):
        s = settle("spreads", "home", line, *score)
        won, lost = won + p * s.won, lost + p * s.lost
    assert implied_by_outcomes(outcomes, line) == pytest.approx(won / (won + lost))


def test_other_handicap_lines_need_the_scores():
    for line in (-1.0, -0.75, 0.75, 1.5):
        assert implied_by_outcomes((0.45, 0.27, 0.28), line) is None
