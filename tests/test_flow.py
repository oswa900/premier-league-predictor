"""Flujo completo: referencias, fuga de datos, cierres, historial, servicio y API. Todos los datos son inventados."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from plp.api.server import create_app
from plp.api.service import NotFound, Service
from plp.data.builds import publish
from plp.data.reconcile import Match, Result
from plp.fsio import canonical_json, read_json, write_json
from plp.live.forecast import ForecastError, Forecaster, decision_time, open_ledger, update_history
from plp.live.ledger import Ledger, LedgerError
from plp.live.season import FDO
from plp.models.reference import EloParams, elo_probabilities, elo_ratings, frequency, outcome
from plp.paths import PROJECT

UTC = timezone.utc
DAY = date(2026, 12, 5)                              # Sábado, en horario de invierno
DECISION = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
IN_WINDOW = DECISION - timedelta(minutes=30)
CLUBS = ("arsenal", "chelsea", "everton", "fulham")


def played(day: date, home: str, away: str, hg: int, ag: int, league: str = "PL", season: str = "2023-24") -> Match:
    return Match(league, season, day, home, away, hg, ag, ("openfootball", "wikipedia"), ("openfootball",))


def history() -> list[Match]:
    out = []
    for i, (h, a) in enumerate((h, a) for h in CLUBS for a in CLUBS if h != a):
        out.append(played(date(2024, 1, 6) + timedelta(days=7 * i), h, a, i % 3, (i + 1) % 2))
    return out


def result(day: str, home: str, away: str, hg: int, ag: int) -> dict:
    return {"day": day, "home": home, "away": away, "home_goals": hg, "away_goals": ag,
            "kickoff": f"{day}T15:00:00+00:00", "sources": [FDO, "wikipedia"]}


def fixture(day: str, home: str, away: str, status: str = "TIMED") -> dict:
    return {"day": day, "home": home, "away": away, "kickoff": f"{day}T15:00:00+00:00", "status": status}


def season(**changes) -> dict:
    fetched = {"fetched_at": "2026-12-04T10:00:00+00:00", "sha256": "x", "revision": "1"}
    return {
        "season": "2026-27", "attribution": "x", "pending": [],
        "origin": {FDO: fetched, "wikipedia": fetched, "openfootball": fetched},
        "results": [
            result("2026-12-03", "arsenal", "fulham", 3, 0),    # D−2: se usa
            result("2026-12-04", "chelsea", "everton", 0, 0),   # D−1: no se usa
        ],
        "fixtures": [fixture("2026-12-05", "arsenal", "chelsea"), fixture("2026-12-12", "everton", "arsenal")],
        **changes,
    }


@pytest.fixture
def ready(paths):
    shutil.copytree(PROJECT / "config", paths.config, ignore=shutil.ignore_patterns("local.properties"))
    publish(paths, Result(matches=history()), ["x"])
    write_json(paths.operational / "season.json", season())
    return paths


def at(when: datetime):
    return lambda: when


def set_season(paths, **changes) -> None:
    write_json(paths.operational / "season.json", season(**changes))


# Referencias

def test_outcome_and_frequency_by_hand():
    assert [outcome(2, 1), outcome(1, 1), outcome(0, 1)] == [0, 1, 2]
    ms = [played(date(2024, 1, i + 1), "arsenal", "chelsea", *s) for i, s in enumerate([(1, 0), (2, 0), (1, 1)])]
    ms.append(played(date(2024, 1, 1), "everton", "fulham", 0, 5, league="CH"))   # Championship no cuenta
    assert frequency(ms, date(2024, 1, 3)) == pytest.approx((3 / 6, 2 / 6, 1 / 6))
    assert frequency(ms, date(2024, 1, 2)) == pytest.approx((3 / 5, 1 / 5, 1 / 5))
    with pytest.raises(ValueError):
        frequency(ms, date(2023, 1, 1))


def test_elo_update_by_hand():
    p = EloParams(k=20, home=0)
    r = elo_ratings([played(date(2024, 1, 1), "arsenal", "chelsea", 1, 0)], date(2024, 1, 1), p)
    assert r == {"arsenal": pytest.approx(1510), "chelsea": pytest.approx(1490)}
    # La suma de los cambios siempre es cero, y la Championship empieza con menos puntos.
    r = elo_ratings([played(date(2024, 1, 1), "arsenal", "chelsea", 3, 3, league="CH")], date(2024, 1, 1), p)
    assert r == {"arsenal": pytest.approx(1350), "chelsea": pytest.approx(1350)}


def test_same_day_matches_do_not_affect_each_other():
    day = date(2024, 1, 1)
    ms = [played(day, "arsenal", "chelsea", 1, 0), played(day, "everton", "fulham", 1, 0)]
    assert elo_ratings(ms, day) == elo_ratings(ms[::-1], day)


@pytest.mark.parametrize("difference", [-5000, -200, 0, 65, 200, 5000])
def test_elo_probabilities_are_valid_and_symmetric(difference):
    p = elo_probabilities(difference, 0.68)
    assert sum(p) == pytest.approx(1) and min(p) > 0
    assert elo_probabilities(-difference, 0.68) == pytest.approx(p[::-1])


def test_davidson_by_hand():
    # Sin diferencia: 1 / (1 + 1 + 0.5)
    assert elo_probabilities(0, 0.5) == pytest.approx((0.4, 0.2, 0.4))
    # Con 400 puntos, ganar es 10 veces más probable que perder.
    p = elo_probabilities(400, 0.68)
    assert p[0] / p[2] == pytest.approx(10)


# Fuga de datos en todo el flujo

def predict(paths) -> bytes:
    return canonical_json(Forecaster(paths).predict("arsenal", "chelsea", DAY))


def test_changing_the_future_does_not_change_the_forecast(ready):
    before = predict(ready)
    base = season()["results"]
    set_season(ready, results=[base[0], result("2026-12-04", "chelsea", "everton", 9, 0)])   # D−1
    assert predict(ready) == before
    set_season(ready, results=[*base, result("2026-12-05", "everton", "chelsea", 0, 9),       # El mismo día
                               result("2026-12-20", "chelsea", "arsenal", 9, 0)])             # Después
    assert predict(ready) == before


def test_changing_the_past_changes_the_forecast(ready):
    before = predict(ready)
    set_season(ready, results=[result("2026-12-03", "arsenal", "fulham", 0, 3), season()["results"][1]])   # D−2
    assert predict(ready) != before
    set_season(ready)
    assert predict(ready) == before
    old = history()
    old[0] = replace(old[0], home_goals=9)
    publish(ready, Result(matches=old), ["x"])
    assert predict(ready) != before


def test_decision_time_follows_london_clock_changes():
    assert decision_time(DAY) == DECISION
    assert decision_time(date(2026, 8, 22)).hour == 17            # Verano británico
    assert decision_time(date(2027, 3, 28)).hour == 18            # El cambio es el 28; la decisión, el 27
    assert decision_time(date(2027, 3, 29)).hour == 17
    assert decision_time(date(2026, 10, 25)).hour == 17
    assert decision_time(date(2026, 10, 26)).hour == 18


def test_inconsistent_sources_stop_the_forecast(ready):
    bad = history() + [played(date(2026, 12, 3), "arsenal", "fulham", 0, 0, season="2026-27")]
    publish(ready, Result(matches=bad), ["x"])
    with pytest.raises(ForecastError, match="no coinciden"):
        Forecaster(ready)


def test_current_season_is_not_counted_twice_and_partial_championship_is_excluded(ready):
    same = history() + [
        played(date(2026, 12, 3), "arsenal", "fulham", 3, 0, season="2026-27"),
        played(date(2026, 9, 1), "coventry", "hull", 3, 0, league="CH", season="2026-27"),
    ]
    publish(ready, Result(matches=same), ["x"])
    matches = Forecaster(ready).matches
    assert len(matches) == len(history()) + 2
    assert not any(m.home == "coventry" for m in matches)


# Datos incompletos

def test_complete_data_has_no_problems(ready):
    f = Forecaster(ready)
    assert f.problems(f.fixtures()[0]) == []


@pytest.mark.parametrize("changes, text", [
    ({"fixtures": [fixture("2026-12-05", "arsenal", "chelsea", "SCHEDULED")]}, "horario"),
    ({"pending": [{"home": "everton", "away": "fulham", "day": "2026-12-03", "reason": "x"}]}, "sin confirmar"),
    ({"fixtures": [fixture("2026-12-05", "arsenal", "chelsea"), fixture("2026-12-03", "everton", "fulham")]},
     "sin resultado"),
])
def test_missing_data_is_reported(ready, changes, text):
    set_season(ready, **changes)
    f = Forecaster(ready)
    assert any(text in p for p in f.problems(f.fixtures()[0]))


def test_results_must_be_downloaded_after_the_cutoff_day(ready):
    old = {"fetched_at": "2026-12-03T23:59:59+00:00", "sha256": "x", "revision": "1"}
    set_season(ready, origin={**season()["origin"], "wikipedia": old})
    f = Forecaster(ready)
    assert f.problems(f.fixtures()[0]) == ["Falta actualizar wikipedia después del 2026-12-03"]


# Historial

def kinds(paths) -> list[str]:
    return [r["kind"] for r in open_ledger(paths).read()]


def test_forecast_is_saved_once_and_only_inside_the_window(ready):
    update_history(ready, at(DECISION - timedelta(hours=1, seconds=1)))
    assert "forecast" not in kinds(ready)
    update_history(ready, at(DECISION - timedelta(hours=1)))
    update_history(ready, at(IN_WINDOW))
    saved = [r["data"] for r in open_ledger(ready).read() if r["kind"] == "forecast"]
    assert len(saved) == 1
    data = saved[0]
    assert data["fixture"] == "2026-27:arsenal:chelsea:2026-12-05"
    assert data["evaluable"] is False and data["phase"] == "pilot" and data["price"] is None
    assert data["prediction"]["cutoff"] == "2026-12-03"


def test_exact_decision_time_is_too_late(ready):
    update_history(ready, at(DECISION))
    assert "forecast" not in kinds(ready)


def test_slow_calculation_is_not_saved_as_if_it_were_on_time(ready):
    # La primera consulta es a tiempo. Al terminar el cálculo, ya pasó el cierre.
    times = iter([DECISION - timedelta(seconds=1)])

    def clock():
        return next(times, DECISION + timedelta(seconds=1))

    update_history(ready, clock)
    assert "forecast" not in kinds(ready)


def test_missed_forecasts_are_recorded_and_never_created_later(ready):
    for _ in range(2):
        update_history(ready, at(DECISION + timedelta(hours=5)))
    records = open_ledger(ready).read()
    assert {r["kind"] for r in records} == {"missed"}
    fixtures = [r["data"]["fixture"] for r in records]
    assert "2026-27:arsenal:chelsea:2026-12-05" in fixtures and len(fixtures) == len(set(fixtures))
    assert all("prediction" not in r["data"] for r in records)


def test_decisions_before_the_pilot_are_not_missed(ready):
    set_season(ready, results=[result("2026-12-01", "arsenal", "fulham", 1, 0)], fixtures=[])
    update_history(ready, at(DECISION))
    assert kinds(ready) == []


def finish(paths, hg: int, ag: int, day: str = "2026-12-05") -> None:
    set_season(paths, results=[*season()["results"], result(day, "arsenal", "chelsea", hg, ag)], fixtures=[])


def test_result_is_closed_once_and_corrections_are_kept(ready):
    update_history(ready, at(IN_WINDOW))
    finish(ready, 2, 1)
    later = DECISION + timedelta(days=2)
    update_history(ready, at(later))
    update_history(ready, at(later))
    assert kinds(ready).count("result") == 1
    finish(ready, 2, 2)
    update_history(ready, at(later))
    closed = [r["data"] for r in open_ledger(ready).read() if r["kind"] == "result"]
    assert [c["score"] for c in closed] == [[2, 1], [2, 2]] and closed[1]["corrects"] == [2, 1]
    item = next(i for i in Service(ready, at(later)).history()["items"] if i["status"] == "closed")
    assert item["score"] == [2, 2] and item["corrected"]


def test_unconfirmed_result_does_not_close_a_forecast(ready):
    update_history(ready, at(IN_WINDOW))
    set_season(ready, fixtures=[], pending=[
        {"home": "arsenal", "away": "chelsea", "day": "2026-12-05", "reason": "falta una segunda fuente"}])
    update_history(ready, at(DECISION + timedelta(days=2)))
    assert "result" not in kinds(ready) and "withdrawn" not in kinds(ready)


def test_moved_match_is_withdrawn_once_and_needs_a_new_forecast(ready):
    update_history(ready, at(IN_WINDOW))
    set_season(ready, fixtures=[fixture("2026-12-19", "arsenal", "chelsea")])
    for _ in range(2):
        update_history(ready, at(DECISION + timedelta(hours=1)))
    assert kinds(ready).count("withdrawn") == 1
    update_history(ready, at(decision_time(date(2026, 12, 19)) - timedelta(minutes=5)))
    assert kinds(ready).count("forecast") == 2
    set_season(ready, results=[*season()["results"], result("2026-12-19", "arsenal", "chelsea", 1, 0)], fixtures=[])
    update_history(ready, at(datetime(2026, 12, 21, tzinfo=UTC)))
    closed = [r["data"]["fixture"] for r in open_ledger(ready).read() if r["kind"] == "result"]
    assert closed == ["2026-27:arsenal:chelsea:2026-12-19"]


def test_postponed_match_is_withdrawn(ready):
    update_history(ready, at(IN_WINDOW))
    set_season(ready, fixtures=[fixture("2026-12-05", "arsenal", "chelsea", "POSTPONED")])
    update_history(ready, at(DECISION + timedelta(hours=1)))
    assert kinds(ready).count("withdrawn") == 1


def ledger_with(tmp_path, n: int) -> Ledger:
    ledger = Ledger(tmp_path / "history")
    for i in range(n):
        ledger.append("prueba", {"i": i}, IN_WINDOW)
    return ledger


def test_edited_deleted_and_reordered_records_are_detected(tmp_path):
    ledger = ledger_with(tmp_path, 3)
    original = ledger.file.read_bytes()
    lines = original.splitlines(keepends=True)
    for changed in (
        original.replace(b'"i":1', b'"i":7'), lines[0] + lines[2], lines[1] + lines[0] + lines[2],
        lines[0] + lines[1], lines[0], b"", original + lines[2],
    ):
        ledger.file.write_bytes(changed)
        with pytest.raises(LedgerError):
            ledger.read()
        with pytest.raises(LedgerError):
            ledger.append("prueba", {}, IN_WINDOW)
    ledger.file.write_bytes(original)
    assert len(ledger.read()) == 3


def test_missing_files_are_detected(tmp_path):
    ledger = ledger_with(tmp_path, 2)
    ledger.file.unlink()
    with pytest.raises(LedgerError):
        ledger.read()
    other = ledger_with(tmp_path / "otro", 2)
    other.head.unlink()
    with pytest.raises(LedgerError):
        other.read()


def test_incomplete_line_is_recovered(tmp_path):
    ledger = ledger_with(tmp_path, 2)
    with open(ledger.file, "ab") as f:
        f.write(b'{"n":3,"kind"')
    assert len(ledger.read()) == 2
    ledger.append("prueba", {"i": 2}, IN_WINDOW)
    assert [r["data"]["i"] for r in ledger.read()] == [0, 1, 2]


def test_record_written_before_a_crash_is_kept(tmp_path):
    ledger = ledger_with(tmp_path, 2)
    head = ledger.head.read_bytes()
    ledger.append("prueba", {"i": 2}, IN_WINDOW)
    ledger.head.write_bytes(head)      # El corte ocurrió antes de confirmar el tercer registro
    assert len(ledger.read()) == 2
    ledger.append("prueba", {"i": 3}, IN_WINDOW)
    assert [r["data"]["i"] for r in ledger.read()] == [0, 1, 2, 3]


# Servicio y API

def test_home_shows_preview_then_saved_and_never_recalculates(ready):
    def first(now):
        return Service(ready, at(now)).home()["days"][0]["matches"][0]

    assert first(IN_WINDOW)["state"] == "preview"
    update_history(ready, at(IN_WINDOW))
    saved = first(DECISION + timedelta(hours=1))
    assert saved["state"] == "saved"
    set_season(ready, results=[result("2026-12-03", "arsenal", "fulham", 0, 9)])
    again = first(DECISION + timedelta(hours=1))
    assert again["prediction"] == saved["prediction"] and again["saved_at"] == saved["saved_at"]


def test_no_forecast_is_shown_after_a_missed_decision(ready):
    m = Service(ready, at(DECISION)).home()["days"][0]["matches"][0]
    assert m["state"] == "missing" and m["prediction"] is None


def test_next_decision_and_market_states(ready):
    home = Service(ready, at(DECISION)).home()
    assert home["next_decision"] == {"at": "2026-12-11T18:00:00+00:00", "day": "2026-12-12", "matches": 1}
    assert {(m["state"], m["count"]) for m in home["markets"]} == {("none", 0)}
    assert all(m["bet"] is None for d in home["days"] for m in d["matches"])


def test_service_refuses_to_show_a_false_evidence_count(ready):
    Ledger(ready.live / "history").append("forecast", {"fixture": "x", "evaluable": True}, IN_WINDOW)
    with pytest.raises(RuntimeError, match="evaluables"):
        Service(ready, at(IN_WINDOW)).markets()


def test_unknown_match(ready):
    with pytest.raises(NotFound):
        Service(ready, at(IN_WINDOW)).match("arsenal-fulham")


@pytest.fixture
def client(ready, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<title>Víspera</title>", encoding="utf-8")
    (tmp_path / "secreto.txt").write_text("no", encoding="utf-8")
    app = create_app(ready, port=7171, clock=at(IN_WINDOW), dist=dist)
    with TestClient(app, base_url="http://127.0.0.1:7171", raise_server_exceptions=False) as c:
        yield c


def test_api_and_console_use_the_same_values(client, ready):
    service = Service(ready, at(IN_WINDOW))
    for path, expected in (
        ("/api/home", service.home()), ("/api/history", service.history()), ("/api/status", service.status()),
        ("/api/matches/arsenal-chelsea", service.match("arsenal-chelsea")),
    ):
        assert client.get(path).json() == json.loads(json.dumps(expected))


@pytest.mark.parametrize("headers", [
    {"Host": "example.com"}, {"Host": "127.0.0.1:9999"}, {"Host": "192.168.1.5:7171"},
    {"Origin": "http://example.com"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"},
])
def test_outside_requests_are_rejected(client, headers):
    r = client.get("/api/home", headers=headers)
    assert r.status_code == 403 and "days" not in r.text


def test_external_link_can_open_the_page_but_not_the_api(client):
    headers = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
    assert client.get("/", headers=headers).status_code == 200


def test_security_headers_are_in_every_response(client):
    for r in (client.get("/"), client.get("/api/home"), client.get("/api/x"),
              client.get("/", headers={"Host": "example.com"})):
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "access-control-allow-origin" not in r.headers


def test_this_version_is_read_only(client):
    for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
        assert client.request(method, "/api/home").status_code == 405


@pytest.mark.parametrize("path", [
    "/../secreto.txt", "/%2e%2e/secreto.txt", "/..%2fsecreto.txt", "/..%5csecreto.txt", "/C:/Windows/win.ini",
])
def test_files_outside_the_web_folder_are_not_served(client, path):
    r = client.get(path)
    assert r.status_code == 404 and r.text != "no"


def test_errors_are_clear_and_do_not_show_details(client, ready):
    assert client.get("/api/matches/x-y").status_code == 404
    (ready.operational / "season.json").unlink()
    r = client.get("/api/home")
    assert r.status_code == 503 and r.json() == {"error": "Falta actualizar la temporada actual"}
    (ready.operational / "season.json").write_text("{", encoding="utf-8")
    r = client.get("/api/home")
    assert r.status_code == 500 and r.json() == {"error": "Error interno"}


def test_modified_history_is_reported(client, ready):
    update_history(ready, at(IN_WINDOW))
    f = open_ledger(ready).file
    f.write_bytes(f.read_bytes().replace(b"arsenal", b"fulham!"))
    r = client.get("/api/history")
    assert r.status_code == 503 and "no es válido" in r.json()["error"]


def test_reading_never_changes_files(client, ready):
    def snapshot():
        return {p: p.read_bytes() for p in ready.home.rglob("*") if p.is_file()}

    before = snapshot()
    for path in ("/", "/api/home", "/api/history", "/api/status", "/api/matches/arsenal-chelsea"):
        assert client.get(path).status_code == 200
    assert snapshot() == before
    assert read_json(ready.live / "history" / "ledger.head.json") is None
