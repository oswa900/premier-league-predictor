"""Lectores, equipos, cruce de fuentes, controles y separación de la prueba. Todos los datos son inventados."""

from __future__ import annotations

import ast
from datetime import date, timedelta

import pytest

from plp.data import builds
from plp.data.builds import DataError, SEAL_DATE, load_dev, load_sealed, publish
from plp.data.reconcile import FC, OF, WK, Match, Named, Result, _reconcile_season
from plp.data.teams import Team, TeamError, Teams
from plp.paths import PROJECT
from plp.sources.parsers import (
    ParseError, RawMatch, decision_cutoff, parse_football_charts, parse_openfootball, parse_wikipedia,
)

HEAD = "= Liga\n\n# Date       Fri Aug 9 2019 - Sun Jul 26 2020 (352d)\n# Teams      20\n\n▪ Matchday 1\n"


# openfootball

def test_both_openfootball_formats_and_inherited_time():
    ms = parse_openfootball(HEAD + """Fri Aug 9
  20:00  Alfa FC             4-1 (4-0)  Beta City
Sat Aug 10 2019
  15:00  Gama & Delta        v Épsilon United  0-0
         Zeta AFC v Eta Town
""")
    assert [(m.home, m.away) for m in ms] == [
        ("Alfa FC", "Beta City"), ("Gama & Delta", "Épsilon United"), ("Zeta AFC", "Eta Town")]
    assert [m.listed_time for m in ms] == ["20:00", "15:00", "15:00"]
    assert [m.played for m in ms] == [True, True, False]
    assert ms[0].day == date(2019, 8, 9) and (ms[0].home_goals, ms[0].away_goals) == (4, 1)


def test_year_uses_the_weekday_even_when_a_season_ends_in_july():
    ms = parse_openfootball(HEAD + "Sun Jul 26\n  Alfa 1-0 Beta\nSat Feb 29\n  Beta 1-0 Alfa\n")
    assert [m.day for m in ms] == [date(2020, 7, 26), date(2020, 2, 29)]


@pytest.mark.parametrize("body, reason", [
    ("Sat Aug 9\n  Alfa 1-0 Beta\n", "fecha"),             # El 9 de agosto de 2019 fue viernes
    ("Alfa 1-0 Beta\n", "sin fecha"),
    ("Fri Aug 9\n  Alfa 1-0 Beta [abandoned]\n", "desconocido"),
    ("Fri Aug 9\n  25:00 Alfa 1-0 Beta\n", "hora"),
    ("Fri Aug 9\n  Alfa 1-0 (2-0) Beta\n", "descanso"),
    ("Fri Aug 9\n  Alfa 2-1 a.e.t. (1-1) Beta\n", "prórroga"),
    ("Fri Aug 9\n  Alfa 1-0 Beta\n (Uno 5'\n", "sin cerrar"),
])
def test_unknown_lines_are_errors(body, reason):
    with pytest.raises(ParseError, match=reason):
        parse_openfootball(HEAD + body)


def test_scorers_playoffs_extra_time_and_awarded_matches():
    ms = parse_openfootball(HEAD + """Fri Aug 9
  Alfa 2-1 (1-0) Beta
      (Uno 5', 90+4'(p);
       Dos 60')
  Beta 1-0 Gama  [awarded]
▪ Semi-finals
Sat May 16
  19:45 Alfa 3-2 pen. 1-1 a.e.t. (1-1, 0-1) Beta
  19:45 Gama v Beta 2-1 a.e.t. (1-1, 0-0)
""")
    assert [(m.regular, m.status, m.played) for m in ms] == [
        (True, "normal", True), (True, "awarded", False),
        (False, "extra_time", False), (False, "extra_time", False)]


# football-charts

FC_HEAD = "league,season,kickoff_utc,home_team,away_team,ft_result,home_goals,away_goals\n"


def test_football_charts_converts_utc_to_the_london_date():
    out = parse_football_charts(
        FC_HEAD
        + "premier,2023-2024,2023-08-11T23:30:00Z,A,B,1:0,1,0\n"   # Verano: en Londres ya es 12
        + "premier,2023-2024,2023-12-11T23:30:00Z,B,A,1:0,1,0\n"   # Invierno: sigue siendo 11
        + "otra,2023-2024,mal,A,B,x,x,x\n"
    )
    assert [m.day for m in out["PL", "2023-24"]] == [date(2023, 8, 12), date(2023, 12, 11)]


def test_football_charts_rejects_inconsistent_scores():
    with pytest.raises(ParseError, match="marcador"):
        parse_football_charts(FC_HEAD + "premier,2023-2024,2023-08-11T19:00:00Z,A,B,2:0,1,0\n")
    with pytest.raises(ParseError, match="columnas"):
        parse_football_charts("league,season\n")


# Wikipedia

def grid(change=None) -> str:
    names = [f"Club {i:02d}" for i in range(20)]
    head = "".join(f'<th><a title="{n}">X</a></th>' for n in names)
    rows = ""
    for i, n in enumerate(names):
        cells = ""
        for j in range(20):
            text = "" if i == j else f"{i % 4}–{j % 3}"
            cells += f"<td>{(change or {}).get((i, j), text)}</td>"
        rows += f'<tr><th><a title="{n}">{n}</a></th>{cells}</tr>'
    return f"<table><tr><td>otra</td></tr></table><table><tr><th>Home \\ Away</th>{head}</tr>{rows}</table>"


def test_wikipedia_reads_linked_scores_notes_and_unplayed_matches():
    html = grid({
        (0, 1): '<a title="Rivalidad">2–1</a>',
        (0, 2): "3–0<sup>[a]</sup>",
        (0, 3): "",
        (0, 4): "—",
    })
    ms = {(m.home, m.away): m for m in parse_wikipedia(html)}
    assert len(ms) == 380
    assert (ms["Club 00", "Club 01"].home_goals, ms["Club 00", "Club 01"].away_goals) == (2, 1)
    assert (ms["Club 00", "Club 02"].home_goals, ms["Club 00", "Club 02"].away_goals) == (3, 0)
    assert not ms["Club 00", "Club 03"].played and not ms["Club 00", "Club 04"].played


@pytest.mark.parametrize("change", [{(0, 1): "pendiente"}, {(0, 1): "2–1 3–0"}, {(3, 3): "1–0"}])
def test_wikipedia_unknown_cells_are_errors(change):
    with pytest.raises(ParseError):
        parse_wikipedia(grid(change))


def test_wikipedia_needs_exactly_one_grid():
    with pytest.raises(ParseError, match="hay 0"):
        parse_wikipedia("<table><tr><td>x</td></tr></table>")
    with pytest.raises(ParseError, match="hay 2"):
        parse_wikipedia(grid() * 2)


# Equipos

def test_names_must_match_exactly_and_respect_dates():
    teams = Teams([Team("a", "A", "AAA"), Team("b", "B", "BBB")], [
        ("x", "Club", "a", None, date(2010, 6, 30)),
        ("x", "Club", "b", date(2010, 7, 1), None),
    ])
    assert teams.resolve("x", "Club", date(2010, 6, 30)) == "a"
    assert teams.resolve("x", "Club", date(2010, 7, 1)) == "b"
    for source, name in (("x", "club"), ("x", "Club "), ("x", "Clu"), ("y", "Club")):
        assert teams.resolve(source, name, date(2011, 1, 1)) is None


def test_invalid_team_configuration_is_rejected():
    a = Team("a", "A", "AAA")
    with pytest.raises(TeamError, match="no existe"):
        Teams([a], [("x", "Club", "z", None, None)])
    with pytest.raises(TeamError, match="se repite"):
        Teams([a], [("x", "Club", "a", None, None), ("x", "Club", "a", date(2020, 1, 1), None)])
    with pytest.raises(TeamError, match="repetidos"):
        Teams([a, Team("b", "B", "AAA")], [])


def test_real_team_configuration_is_valid():
    teams = Teams.load(PROJECT / "config")
    day = date(2020, 1, 1)
    assert teams.resolve(OF, "Manchester United FC", day) == "manutd"
    assert teams.resolve(WK, "Manchester City F.C.", day) == "mancity"
    assert teams.resolve(FC, "Sheffield Wed", day) == "sheffieldwed"
    assert teams.resolve(OF, "Manchester", day) is None


# Cruce: se introducen errores a propósito para demostrar que los controles los detectan

def league(size: int = 20) -> list[Named]:
    """Calendario completo en el que cada equipo juega una vez por semana."""
    ids = [f"t{i:02d}" for i in range(size)]
    out = []
    order = ids[:]
    for r in range(size - 1):
        for k in range(size // 2):
            h, a = order[k], order[-1 - k]
            if (r + k) % 2:
                h, a = a, h
            goals = ((r + k) % 4, (r * k) % 3)
            first = date(2010, 8, 14) + timedelta(days=7 * r)
            second = first + timedelta(days=7 * (size - 1))
            out.append(Named(h, a, RawMatch(h, a, first, *goals)))
            out.append(Named(a, h, RawMatch(a, h, second, *goals)))
        order = [order[0], order[-1], *order[1:-1]]
    return out


def edit(matches: list[Named], i: int, **changes) -> list[Named]:
    from dataclasses import replace

    out = list(matches)
    out[i] = Named(out[i].home, out[i].away, replace(out[i].raw, **changes))
    return out


def other_score(m: Named) -> dict[str, int]:
    return {"home_goals": m.score[0] + 1}


def run(base, second, *, name="PL", complete=True) -> Result:
    result = Result()
    _reconcile_season(name, "2010-11", base, second, complete, result)
    return result


def without_dates(matches: list[Named]) -> list[Named]:
    from dataclasses import replace

    return [Named(m.home, m.away, replace(m.raw, day=None)) for m in matches]


def test_clean_season_passes():
    base = league()
    r = run(base, {WK: without_dates(base), FC: base})
    assert r.ok and len(r.matches) == 380 and not r.rejected and not r.conflicts
    assert r.matches[0].score_sources == (OF, WK, FC) and r.matches[0].date_sources == (OF, FC)


def test_one_wrong_score_is_rejected_and_two_fail_the_gate():
    base = league()
    one = edit(without_dates(base), 5, **other_score(base[5]))
    r = run(base, {WK: one})
    assert r.ok and len(r.matches) == 379
    assert [x["reason"] for x in r.rejected] == ["marcadores sin mayoría"]
    assert [x["type"] for x in r.conflicts] == ["marcador"]
    r = run(base, {WK: edit(one, 9, **other_score(base[9]))})
    assert not r.ok and any("378 de 380 marcadores" in p for p in r.problems)


def test_majority_corrects_the_base_source():
    good = league()
    base = edit(good, 5, **other_score(good[5]))
    r = run(base, {WK: without_dates(good), FC: good})
    found = next(m for m in r.matches if (m.home, m.away) == (good[5].home, good[5].away))
    assert (found.home_goals, found.away_goals) == good[5].score
    assert found.score_sources == (WK, FC) and len(r.conflicts) == 1


def test_missing_second_score_fails_the_gate():
    base = league()
    r = run(base, {WK: edit(without_dates(base), 0, home_goals=None, away_goals=None)})
    assert any("379 de 380" in p for p in r.problems)
    assert [x["reason"] for x in r.rejected] == ["falta una segunda fuente"]


def test_different_date_excludes_the_match_and_many_fail_the_gate():
    base = league()
    shifted = base
    for i in range(4):
        shifted = edit(shifted, i, day=base[i].raw.day + timedelta(days=1))
    three = edit(shifted, 3, day=base[3].raw.day)
    r = run(base, {WK: without_dates(base), FC: three})
    assert len(r.matches) == 377 and {x["reason"] for x in r.rejected} == {"fechas distintas sin mayoría"}
    assert not any("fechas" in p for p in r.problems)
    r = run(base, {WK: without_dates(base), FC: shifted})
    assert any("376 de 380 fechas" in p for p in r.problems)


def test_calendar_errors_fail_the_gate():
    base = league()
    second = {WK: without_dates(base)}
    assert any("379 partidos" in p for p in run(base[1:], second).problems)
    assert any("repetidos" in p for p in run(base[1:] + [base[1]], second).problems)
    assert any("imposibles" in p for p in run(edit(base, 0, home_goals=40), second).problems)
    same_day = next(m.raw.day for m in base[1:] if m.home == base[0].home and m.raw.day != base[0].raw.day)
    assert any("dos partidos el" in p for p in run(edit(base, 0, day=same_day), second).problems)


def test_matches_on_consecutive_days_are_listed_for_review():
    base = league()
    other = next(m.raw.day for m in base[1:] if base[0].home in (m.home, m.away) and m.raw.day > base[0].raw.day)
    r = run(edit(base, 0, day=other - timedelta(days=1)), {WK: without_dates(base)})
    assert any(x["team"] == base[0].home for x in r.reviews)


def test_repeated_second_source_needs_exact_date_and_score():
    base = league()
    extra = edit(base, 0, day=base[0].raw.day + timedelta(days=300))[0]
    r = run(base, {WK: without_dates(base), FC: base + [extra]})
    assert r.ok and r.conflicts[0]["resolved"] is True and len(r.matches) == 380
    moved = edit(base, 0, day=base[0].raw.day + timedelta(days=1)) + [extra]
    r = run(base, {WK: without_dates(base), FC: moved})
    assert r.conflicts[0]["resolved"] is False and len(r.matches) == 379
    assert [x["reason"] for x in r.rejected] == ["registro repetido sin coincidencia exacta"]
    assert r.seasons[0]["date_agreement"] == {"compared": 380, "agreed": 379}


def test_championship_allows_one_source_and_excludes_awarded_matches():
    base = edit(league(24), 7, status="awarded")
    r = run(base, {}, name="CH")
    assert r.ok and len(r.matches) == 551
    assert [x["reason"] for x in r.rejected] == ["resultado administrativo"]
    # Con segunda fuente, solo se descuenta el resultado administrativo: no puede faltar ninguno más.
    full = league(24)
    assert not run(full, {FC: full[1:]}, name="CH").ok
    assert run(base, {FC: full}, name="CH").ok


def test_current_season_needs_two_sources_per_score():
    base = league()
    future = {"home_goals": None, "away_goals": None}
    for i in range(2, 380):
        base = edit(base, i, **future)
    wiki = edit(without_dates(base), 1, **future)
    r = run(base, {WK: wiki}, complete=False)
    assert r.ok and len(r.matches) == 1
    assert [x["reason"] for x in r.rejected] == ["falta una segunda fuente"]


# Versiones y separación de la prueba

def sample() -> Result:
    days = [SEAL_DATE - timedelta(days=1), SEAL_DATE, SEAL_DATE + timedelta(days=30)]
    return Result(matches=[Match("PL", "x", d, f"h{i}", "a", 1, 0, (OF, WK), (OF,)) for i, d in enumerate(days)])


def test_seal_date_and_split(paths):
    assert SEAL_DATE == date(2024, 8, 1)
    publish(paths, sample(), ["a"])
    assert [m.day for m in load_dev(paths)] == [date(2024, 7, 31)]
    assert [m.day for m in load_sealed(paths)] == [date(2024, 8, 1), date(2024, 8, 31)]


def test_development_never_opens_the_sealed_file(paths, monkeypatch):
    publish(paths, sample(), ["a"])
    opened = []
    real = builds._read_db
    monkeypatch.setattr(builds, "_read_db", lambda p: opened.append(p.name) or real(p))
    load_dev(paths)
    assert opened == ["dev.sqlite"]


def test_development_works_without_the_sealed_file(paths):
    report = publish(paths, sample(), ["a"])
    (paths.processed / "builds" / report["version"] / "sealed.sqlite").unlink()
    assert len(load_dev(paths)) == 1


def test_failed_build_keeps_the_previous_version(paths):
    first = publish(paths, sample(), ["a"])
    bad = sample()
    bad.matches.pop()
    bad.problems.append("error")
    assert publish(paths, bad, ["b"])["ok"] is False
    assert builds.current(paths)[1]["version"] == first["version"]
    assert len(load_sealed(paths)) == 2 and (paths.processed / "failed.json").exists()


def test_same_data_gives_the_same_version(paths):
    a, b = publish(paths, sample(), ["a"]), publish(paths, sample(), ["a"])
    assert a["version"] == b["version"]
    changed = sample()
    changed.matches[0] = Match("PL", "x", changed.matches[0].day, "h0", "a", 2, 0, (OF, WK), (OF,))
    assert publish(paths, changed, ["a"])["version"] != a["version"]


def test_version_does_not_depend_on_the_input_order(paths):
    a = publish(paths, sample(), ["a"])
    other = sample()
    other.matches.reverse()
    assert publish(paths, other, ["a"])["version"] == a["version"]


def test_modified_data_is_detected(paths):
    import sqlite3
    from contextlib import closing

    report = publish(paths, sample(), ["a"])
    with closing(sqlite3.connect(paths.processed / "builds" / report["version"] / "dev.sqlite")) as db, db:
        db.execute("UPDATE matches SET home_goals = 9")
    with pytest.raises(DataError, match="cambiaron"):
        load_dev(paths)


def test_no_data_gives_a_clear_error(paths):
    with pytest.raises(DataError, match="Todavía"):
        load_dev(paths)


# Agregar un módulo a esta lista es una decisión deliberada que debe justificarse.
# live/forecast.py actualiza la fuerza de los equipos en vivo, pero no calcula métricas.
# evaluation/final_test.py registra el uso de la prueba antes de leer los datos.
MAY_USE_SEALED = {"data/builds.py", "live/forecast.py", "evaluation/final_test.py"}


def test_only_approved_modules_can_use_the_sealed_data():
    for path in (PROJECT / "src" / "plp").rglob("*.py"):
        name = path.relative_to(PROJECT / "src" / "plp").as_posix()
        if name in MAY_USE_SEALED:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            words = [getattr(node, "id", None), getattr(node, "attr", None)]
            if isinstance(node, ast.alias):
                words.append(node.name)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                words.append("load_sealed" if "sealed.sqlite" in node.value else None)
            assert "load_sealed" not in words and "_read_db" not in words, name


def test_decision_cutoff_is_two_days_before_the_match():
    assert decision_cutoff(date(2026, 12, 2)) == date(2026, 11, 30)
    assert decision_cutoff(date(2024, 3, 1)) == date(2024, 2, 28)
