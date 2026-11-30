"""Temporada actual: dos fuentes por resultado, horarios y controles. Todos los datos son inventados."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from plp.data.reconcile import OF, WK
from plp.data.teams import Team, Teams
from plp.live.season import FDO, Fixture, SeasonError, combine, parse_fixtures, rebuild
from plp.sources.parsers import ParseError, RawMatch

IDS = [f"t{i:02d}" for i in range(20)]
TEAMS = Teams(
    [Team(t, t, t) for t in IDS],
    [(s, t, t, None, None) for s in (OF, WK) for t in IDS] + [(FDO, str(i), t, None, None) for i, t in enumerate(IDS)],
)
PAIRS = [(h, a) for h in IDS for a in IDS if h != a]
START = datetime(2026, 8, 22, 14, 0, tzinfo=timezone.utc)


def data(played: int = 2):
    """Los primeros `played` partidos terminaron 2-1 en todas las fuentes."""
    fixtures, wiki, base = [], [], []
    for i, (h, a) in enumerate(PAIRS):
        done = i < played
        kickoff = START + timedelta(days=i)
        score = (2, 1) if done else None
        goals = score or (None, None)
        fixtures.append(Fixture(h, a, kickoff, "FINISHED" if done else "TIMED", score))
        wiki.append(RawMatch(h, a, None, *goals))
        base.append(RawMatch(h, a, fixtures[-1].day, *goals))
    return fixtures, wiki, base


def test_results_confirmed_by_other_sources():
    out = combine(*data(), TEAMS)
    assert len(out["results"]) == 2 and not out["pending"] and len(out["fixtures"]) == 378
    assert out["results"][0]["sources"] == [FDO, OF, WK]


def test_wikipedia_is_enough_when_openfootball_is_late():
    fixtures, wiki, base = data()
    base[1] = replace(base[1], home_goals=None, away_goals=None, day=date(2026, 12, 25))
    out = combine(fixtures, wiki, base, TEAMS)
    assert out["results"][1]["sources"] == [FDO, WK]


def change(kind: str):
    fixtures, wiki, base = data()
    if kind == "falta una segunda fuente":
        wiki[0] = replace(wiki[0], home_goals=None, away_goals=None)
        base[0] = replace(base[0], home_goals=None, away_goals=None)
    elif kind == "marcadores distintos":
        wiki[0] = replace(wiki[0], home_goals=3)
    elif kind == "fechas distintas":
        base[0] = replace(base[0], day=base[0].day + timedelta(days=1))
    elif kind == "resultado administrativo":
        fixtures[0] = replace(fixtures[0], status="AWARDED", score=None)
    else:
        fixtures[0] = replace(fixtures[0], status="IN_PLAY", score=None)
    return fixtures, wiki, base


@pytest.mark.parametrize("kind", [
    "falta una segunda fuente", "marcadores distintos", "fechas distintas", "resultado administrativo",
    f"{FDO} todavía no lo da por terminado",
])
def test_doubtful_results_are_not_used(kind):
    out = combine(*change(kind), TEAMS)
    assert [p["reason"] for p in out["pending"]] == [kind]
    assert len(out["results"]) == 1


def test_incomplete_calendar_is_an_error():
    fixtures, wiki, base = data()
    with pytest.raises(SeasonError, match="calendario"):
        combine(fixtures[1:], wiki, base, TEAMS)
    with pytest.raises(SeasonError, match="calendario"):
        combine(fixtures[1:] + [fixtures[1]], wiki, base, TEAMS)
    with pytest.raises(SeasonError, match=WK):
        combine(fixtures, wiki[1:], base, TEAMS)
    with pytest.raises(SeasonError, match="repetido"):
        combine(fixtures, wiki + [wiki[0]], base, TEAMS)


def row(**changes) -> dict:
    out = {
        "utcDate": "2026-08-22T14:00:00Z", "status": "FINISHED", "homeTeam": {"id": 0}, "awayTeam": {"id": 1},
        "score": {"duration": "REGULAR", "fullTime": {"home": 2, "away": 1}},
    }
    return {**out, **changes}


def parse(*rows) -> list[Fixture]:
    return parse_fixtures(json.dumps({"matches": rows}).encode(), TEAMS)


def test_reads_finished_and_pending_matches():
    empty = {"duration": "REGULAR", "fullTime": {"home": None, "away": None}}
    a, b = parse(row(), row(status="TIMED", score=empty, utcDate="2026-08-22T23:30:00Z"))
    assert a.score == (2, 1) and b.score is None
    assert b.day == date(2026, 8, 23)   # 00:30 del día siguiente en Londres


def test_score_of_a_match_in_progress_is_ignored():
    assert parse(row(status="IN_PLAY"))[0].score is None


@pytest.mark.parametrize("changes", [
    {"status": "NUEVO"},
    {"utcDate": "2026-08-22"},
    {"score": {"duration": "EXTRA_TIME", "fullTime": {"home": 2, "away": 1}}},
    {"score": {"duration": "REGULAR", "fullTime": {"home": None, "away": 1}}},
    {"score": {"duration": "REGULAR", "fullTime": {"home": 99, "away": 1}}},
    {"score": {}},
])
def test_unexpected_data_is_an_error(changes):
    with pytest.raises(ParseError):
        parse(row(**changes))


def test_unknown_team_is_an_error():
    with pytest.raises(SeasonError, match="999"):
        parse(row(homeTeam={"id": 999}))


def test_missing_source_keeps_the_previous_file(paths):
    f = paths.operational / "season.json"
    f.parent.mkdir(parents=True)
    f.write_text("anterior", encoding="utf-8")
    with pytest.raises(SeasonError, match="Falta descargar"):
        rebuild(paths, TEAMS)
    assert f.read_text(encoding="utf-8") == "anterior"
