"""Flujo completo: referencias, fuga de datos, cierres, historial, servicio y API. Todos los datos son inventados."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from helpers import (
    CLUBS, DAY, DECISION, IN_WINDOW, PROTOCOL, UTC, at, fixture, history, played, prepare, result, season,
    set_season, small_pilot, train_model,
)
from plp.api.server import COOLDOWN, TOKEN_HEADER, create_app
from plp.api.service import BadRequest, NotFound, Service
from plp.data.builds import publish
from plp.data.reconcile import Result
from plp.fsio import canonical_json, read_json
from plp.live import production
from plp.live.forecast import (
    ForecastError, Forecaster, decision_time, model_cutoff, open_ledger, save_forecasts, settle_history,
)
from plp.live.ledger import Ledger, LedgerError
from plp.live.season import FDO
from plp.lock import ProcessLock
from plp.models.reference import EloParams, elo_probabilities, elo_ratings, frequency, outcome

LIVE = PROTOCOL["live"]


@pytest.fixture
def ready(paths, monkeypatch, tmp_path):
    small_pilot(monkeypatch, tmp_path)
    return prepare(paths)


def save(paths, clock, *, pinned: bool = False) -> int:
    return save_forecasts(open_ledger(paths), Forecaster(paths), production.load_active(paths, PROTOCOL), LIVE, clock,
                          pinned=pinned)


def settle(paths, when: datetime) -> dict:
    return dict(settle_history(open_ledger(paths), Forecaster(paths), at(when)))


def update(paths, when: datetime) -> None:
    save(paths, at(when))
    settle(paths, when)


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


# Fuga de datos en todo el flujo en vivo

def predict(paths) -> bytes:
    """Vuelve a entrenar con los datos guardados y calcula el pronóstico completo."""
    f = Forecaster(paths)
    model = production.train(
        PROTOCOL, read_json(production.FROZEN), production.pilot_rules(), f.matches, model_cutoff(IN_WINDOW), "x")
    out = f.predict(model, LIVE, "arsenal", "chelsea", DAY)
    return canonical_json(out)


def test_changing_the_future_does_not_change_the_forecast(ready):
    before = predict(ready)
    base = season()["results"]
    set_season(ready, results=[base[0], result("2026-12-04", "brighton", "everton", 9, 0)])   # D−1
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


def test_model_cutoff_is_d_minus_2_for_tomorrow():
    assert model_cutoff(IN_WINDOW) == DAY - timedelta(days=2)
    # A las 23:30 UTC, en el verano británico ya es el día siguiente en Londres.
    assert model_cutoff(datetime(2026, 8, 20, 23, 30, tzinfo=UTC)) == date(2026, 8, 20)
    assert model_cutoff(datetime(2026, 12, 20, 23, 30, tzinfo=UTC)) == date(2026, 12, 19)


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


def test_a_new_download_with_the_same_results_does_not_change_the_data_version(ready):
    before = Forecaster(ready).data_version
    later = {"fetched_at": "2026-12-04T16:00:00+00:00", "sha256": "otro", "revision": "2"}
    set_season(ready, origin={k: later for k in season()["origin"]})
    assert Forecaster(ready).data_version == before
    set_season(ready, results=[])
    assert Forecaster(ready).data_version != before


# Datos incompletos

def problems(paths, *, pinned: bool = False) -> list[str]:
    f = Forecaster(paths)
    return f.problems(f.fixtures()[0], production.load_active(paths, PROTOCOL), pinned=pinned)


def test_complete_data_has_no_problems(ready):
    assert problems(ready) == []


@pytest.mark.parametrize("changes, text", [
    ({"fixtures": [fixture("2026-12-05", "arsenal", "chelsea", "SCHEDULED")]}, "horario"),
    ({"pending": [{"home": "everton", "away": "fulham", "day": "2026-12-03", "reason": "x"}]}, "sin confirmar"),
    ({"fixtures": [fixture("2026-12-05", "arsenal", "chelsea"), fixture("2026-12-03", "everton", "fulham")]},
     "sin resultado"),
    ({"results": [season()["results"][0]]}, "últimos resultados"),
])
def test_missing_data_is_reported(ready, changes, text):
    set_season(ready, **changes)
    assert any(text in p for p in problems(ready))


def test_results_must_be_downloaded_after_the_cutoff_day(ready):
    old = {"fetched_at": "2026-12-03T23:59:59+00:00", "sha256": "x", "revision": "1"}
    set_season(ready, origin={**season()["origin"], "wikipedia": old})
    assert problems(ready) == ["Falta actualizar Wikipedia después del 2026-12-03"]


def test_old_or_pinned_model_is_reported(ready):
    assert problems(ready, pinned=True) == ["Se usa una versión anterior del modelo"]
    train_model(ready, IN_WINDOW - timedelta(days=1))
    assert problems(ready) == ["El modelo usa datos hasta el 2026-12-02"]


# Historial de pronósticos

def kinds(paths) -> list[str]:
    return [r["kind"] for r in open_ledger(paths).read()]


def forecasts(paths) -> list[dict]:
    return [r["data"] for r in open_ledger(paths).read() if r["kind"] == "forecast"]


def test_forecast_is_saved_once_and_only_inside_the_window(ready):
    assert save(ready, at(DECISION - timedelta(hours=1, seconds=1))) == 0
    assert save(ready, at(DECISION - timedelta(hours=1))) == 4
    assert save(ready, at(IN_WINDOW)) == 0
    data = forecasts(ready)[0]
    assert data["fixture"] == "2026-27:arsenal:chelsea:2026-12-05"
    assert data["evaluable"] is False and data["phase"] == "pilot" and data["price"] is None
    assert data["prediction"]["cutoff"] == "2026-12-03" and data["prediction"]["model"] == "poisson-h365"
    assert data["problems"] == [] and data["origin"][FDO]["revision"] == "1"


def test_exact_decision_time_is_too_late(ready):
    assert save(ready, at(DECISION)) == 0


def test_slow_calculation_is_not_saved_as_if_it_were_on_time(ready):
    # La primera consulta es a tiempo. Al terminar el cálculo, ya pasó el cierre.
    times = iter([DECISION - timedelta(seconds=1)])
    assert save(ready, lambda: next(times, DECISION + timedelta(seconds=1))) == 0
    assert kinds(ready) == []


def test_missed_forecasts_are_recorded_and_never_created_later(ready):
    for _ in range(2):
        update(ready, DECISION + timedelta(hours=5))
    records = open_ledger(ready).read()
    assert {r["kind"] for r in records} == {"missed"}
    found = [r["data"]["fixture"] for r in records]
    assert "2026-27:arsenal:chelsea:2026-12-05" in found and len(found) == len(set(found))
    assert all("prediction" not in r["data"] for r in records)


def test_decisions_before_the_pilot_are_not_missed(ready):
    set_season(ready, results=[result("2026-12-01", "arsenal", "fulham", 1, 0)], fixtures=[])
    assert settle(ready, DECISION) == {}


def finish(paths, hg: int, ag: int) -> None:
    done = result("2026-12-05", "arsenal", "chelsea", hg, ag)
    set_season(paths, results=[*season()["results"], done], fixtures=season()["fixtures"][1:])


def test_result_is_closed_once_and_corrections_are_kept(ready):
    save(ready, at(IN_WINDOW))
    finish(ready, 2, 1)
    later = DECISION + timedelta(days=2)
    assert settle(ready, later)["result"] == 1
    assert "result" not in settle(ready, later)
    finish(ready, 2, 2)
    settle(ready, later)
    closed = [r["data"] for r in open_ledger(ready).read() if r["kind"] == "result"]
    assert [c["score"] for c in closed] == [[2, 1], [2, 2]] and closed[1]["corrects"] == [2, 1]
    h = Service(ready, at(later)).history()
    item = next(i for i in h["items"] if i["status"] == "closed")
    assert item["score"] == [2, 2] and item["corrected"]
    expected = max(range(3), key=lambda k: item["outcomes"][k]) == 1
    assert item["hit"] == expected and h["hits"] == {"hit": int(expected), "total": 1} and h["evaluable"] == 0


def test_unconfirmed_result_does_not_close_a_forecast(ready):
    save(ready, at(IN_WINDOW))
    set_season(ready, fixtures=season()["fixtures"][1:], pending=[
        {"home": "arsenal", "away": "chelsea", "day": "2026-12-05", "reason": "falta una segunda fuente"}])
    done = settle(ready, DECISION + timedelta(days=2))
    assert "result" not in done and "withdrawn" not in done


def test_moved_match_is_withdrawn_once_and_needs_a_new_forecast(ready):
    save(ready, at(IN_WINDOW))
    moved = fixture("2026-12-19", "arsenal", "chelsea")
    set_season(ready, fixtures=[moved, *season()["fixtures"][1:]])
    assert settle(ready, DECISION + timedelta(hours=1))["withdrawn"] == 1
    assert "withdrawn" not in settle(ready, DECISION + timedelta(hours=1))
    assert save(ready, at(decision_time(date(2026, 12, 19)) - timedelta(minutes=5))) == 1
    set_season(ready, results=[*season()["results"], result("2026-12-19", "arsenal", "chelsea", 1, 0)], fixtures=[])
    settle(ready, datetime(2026, 12, 21, tzinfo=UTC))
    closed = [r["data"]["fixture"] for r in open_ledger(ready).read() if r["kind"] == "result"]
    assert closed == ["2026-27:arsenal:chelsea:2026-12-19"]


def test_postponed_match_is_withdrawn_and_not_forecast(ready):
    save(ready, at(IN_WINDOW))
    postponed = fixture("2026-12-05", "arsenal", "chelsea", "POSTPONED")
    set_season(ready, fixtures=[postponed, *season()["fixtures"][1:]])
    assert settle(ready, DECISION + timedelta(hours=1))["withdrawn"] == 1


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


# Servicio

def test_home_shows_preview_then_saved_and_never_recalculates(ready):
    def view(now):
        return Service(ready, at(now)).match("arsenal-chelsea")

    assert view(IN_WINDOW)["state"] == "preview"
    save(ready, at(IN_WINDOW))
    saved = view(DECISION + timedelta(hours=1))
    assert saved["state"] == "saved"
    # Un cambio pequeño: el control del modelo rechaza los grandes.
    before = read_json(ready.models / "current.json")["active"]
    set_season(ready, results=[result("2026-12-03", "arsenal", "fulham", 2, 0), season()["results"][1]])
    train_model(ready, DECISION + timedelta(days=1))
    assert read_json(ready.models / "current.json")["active"] != before
    again = view(DECISION + timedelta(hours=1))
    assert again["prediction"] == saved["prediction"] and again["saved_at"] == saved["saved_at"]


def test_no_forecast_is_shown_after_a_missed_decision(ready):
    service = Service(ready, at(DECISION))
    m = service.home()["days"][0]["matches"][0]
    assert m["state"] == "missing" and m["outcomes"] is None and m["over25"] is None
    assert service.match("arsenal-chelsea")["prediction"] is None
    assert {r["day"] for r in service.forecasts()["items"]} == {"2026-12-12"}


def test_home_and_market_states_come_from_the_test(ready):
    home = Service(ready, at(DECISION)).home()
    assert home["next_decision"] == {"at": "2026-12-11T18:00:00+00:00", "day": "2026-12-12", "matches": 1}
    assert {m["state"] for m in home["markets"]} == {"none"}
    assert {m["reason"] for m in home["markets"]} == {"El modelo no superó la prueba de resultados"}
    assert all(m["bet"] is None for d in home["days"] for m in d["matches"])


def test_every_view_uses_the_same_probabilities(ready):
    service = Service(ready, at(IN_WINDOW))
    brief = service.home()["days"][0]["matches"][0]
    full = service.match(brief["id"])["prediction"]
    row = next(r for r in service.forecasts()["items"]
               if r["id"] == brief["id"] and r["option"]["key"] == "h2h:home")
    assert brief["outcomes"] == full["outcomes"] and row["option"] in full["options"]
    assert row["option"]["probability"] == pytest.approx(brief["outcomes"][0])


def test_table_by_hand(ready):
    set_season(ready, results=[
        result("2026-12-01", "arsenal", "fulham", 3, 0), result("2026-12-02", "chelsea", "arsenal", 1, 1),
        result("2026-12-03", "fulham", "chelsea", 2, 1),
    ])
    (ready.config / "deductions.csv").write_text(
        "season,team,points,day,source\n2026-27,fulham,2,2026-12-03,https://example.com\n"
        "2025-26,arsenal,9,2025-12-03,https://example.com\n", encoding="utf-8")
    t = Service(ready, at(IN_WINDOW)).table()
    rows = {r["team"]["id"]: r for r in t["rows"]}
    keys = ("played", "won", "drawn", "lost", "for", "against", "difference", "deducted", "points")
    assert [rows["arsenal"][k] for k in keys] == [2, 1, 1, 0, 4, 1, 3, 0, 4]
    assert [rows["fulham"][k] for k in keys] == [2, 1, 0, 1, 2, 4, -2, 2, 1]
    assert [rows["chelsea"][k] for k in keys] == [2, 0, 1, 1, 2, 3, -1, 0, 1]
    # Chelsea y Fulham tienen 1 punto, pero Chelsea tiene mejor diferencia de goles.
    assert [rows[x]["position"] for x in ("arsenal", "chelsea")] == [1, 2]
    assert len(t["deductions"]) == 1 and sum(r["played"] for r in t["rows"]) == 6


def test_calendar_team_and_simulator(ready):
    service = Service(ready, at(IN_WINDOW))
    c = service.calendar()["matches"]
    assert len(c) == 7 and [m["kickoff"] for m in c] == sorted(m["kickoff"] for m in c)
    assert next(m for m in c if m["home"]["id"] == "arsenal" and m["score"])["score"] == [3, 0]
    team = service.team("arsenal")
    assert [m["id"] for m in team["next"]] == ["arsenal-chelsea", "everton-arsenal"]
    assert team["recent"][0]["result"] == "won" and set(team["strength"]) == {"attack", "defense"}
    assert len(service.teams()["items"]) == len(CLUBS)
    with pytest.raises(NotFound):
        service.team("leeds")
    a, b = service.simulate("chelsea", "arsenal"), service.simulate("arsenal", "chelsea")
    assert a["prediction"]["outcomes"] != b["prediction"]["outcomes"]
    for pair in (("arsenal", "arsenal"), ("arsenal", "leeds"), (None, "arsenal"), ("arsenal", ["x"])):
        with pytest.raises((BadRequest, TypeError)):
            service.simulate(*pair)
    assert kinds(ready) == []


def test_performance_and_status(ready):
    service = Service(ready, at(IN_WINDOW))
    p = service.performance()
    assert p["hypothesis"]["passed"] is False and p["matches"]["total"] == 810
    assert p["models"]["elo"]["log_loss"] < p["models"]["selected"]["log_loss"]
    s = service.status()
    assert s["model"]["ok"] and s["model"]["current"] and s["credits"]["spent"] == 0
    assert s["automation"]["last"] is None


def test_unknown_match(ready):
    with pytest.raises(NotFound):
        Service(ready, at(IN_WINDOW)).match("arsenal-fulham")


# API

@pytest.fixture
def site(ready, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<title>Víspera</title>", encoding="utf-8")
    (tmp_path / "secreto.txt").write_text("no", encoding="utf-8")
    calls: list = []

    def make(action=lambda p: calls.append(p), clock=at(IN_WINDOW)):
        app = create_app(ready, port=7171, clock=clock, dist=dist, update=action)
        return TestClient(app, base_url="http://127.0.0.1:7171", raise_server_exceptions=False)

    return make, calls


@pytest.fixture
def client(site):
    with site[0]() as c:
        yield c


def headers(client, **changes) -> dict[str, str]:
    token = client.get("/api/session").json()["token"]
    out = {"Origin": "http://127.0.0.1:7171", TOKEN_HEADER: token, "Content-Type": "application/json", **changes}
    return {k: v for k, v in out.items() if v is not None}


def test_api_and_console_use_the_same_values(client, ready):
    service = Service(ready, at(IN_WINDOW))
    for path, expected in (
        ("home", service.home()), ("calendar", service.calendar()), ("forecasts", service.forecasts()),
        ("table", service.table()), ("teams", service.teams()), ("teams/arsenal", service.team("arsenal")),
        ("history", service.history()), ("performance", service.performance()), ("status", service.status()),
        ("matches/arsenal-chelsea", service.match("arsenal-chelsea")),
    ):
        assert client.get(f"/api/{path}").json() == json.loads(json.dumps(expected)), path
    body = {"home": "arsenal", "away": "chelsea"}
    assert client.post("/api/simulate", json=body, headers=headers(client)).json() == json.loads(
        json.dumps(service.simulate("arsenal", "chelsea")))


@pytest.mark.parametrize("bad", [
    {"Host": "example.com"}, {"Host": "127.0.0.1:9999"}, {"Host": "192.168.1.5:7171"},
    {"Origin": "http://example.com"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"},
])
def test_outside_requests_are_rejected(client, bad):
    for path in ("/api/home", "/api/session"):
        r = client.get(path, headers=bad)
        assert r.status_code == 403 and "days" not in r.text and "token" not in r.text


def test_external_link_can_open_the_page_but_not_the_api(client):
    bad = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
    assert client.get("/", headers=bad).status_code == 200


def test_security_headers_are_in_every_response(client):
    for r in (client.get("/"), client.get("/api/home"), client.get("/api/x"), client.post("/api/update"),
              client.get("/", headers={"Host": "example.com"})):
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "access-control-allow-origin" not in r.headers


@pytest.mark.parametrize("change, code", [
    ({TOKEN_HEADER: None}, 403), ({TOKEN_HEADER: "otro"}, 403), ({"Origin": None}, 403),
    ({"Origin": "http://example.com"}, 403), ({"Sec-Fetch-Site": "cross-site"}, 403),
    ({"Content-Type": "text/plain"}, 415), ({"Content-Type": None}, 415),
])
def test_actions_need_the_origin_token_and_json(site, change, code):
    make, calls = site
    with make() as c:
        h = headers(c, **change)
        for path in ("/api/update", "/api/simulate"):
            assert c.post(path, content=b'{"home":"arsenal","away":"chelsea"}', headers=h).status_code == code
    assert calls == []


def test_other_methods_and_paths_are_rejected(client):
    h = headers(client)
    for method, path in (("PUT", "/api/update"), ("DELETE", "/api/history"), ("OPTIONS", "/api/update"),
                         ("POST", "/api/home"), ("POST", "/")):
        assert client.request(method, path, headers=h).status_code == 405


def test_invalid_simulations_have_clear_errors(client):
    h = headers(client)
    for body in (b"{", b"[]", b"{}", b'{"home":"arsenal"}', b'{"home":1,"away":"chelsea"}',
                 b'{"home":"arsenal","away":"arsenal"}', b'{"home":"arsenal","away":"leeds"}',
                 b'{"home":"arsenal","away":"chelsea","x":1}'):
        r = client.post("/api/simulate", content=body, headers=h)
        assert r.status_code == 400 and r.json()["error"], body
    assert client.post("/api/simulate", content=b" " * 5000, headers=h).status_code == 413


def wait(client) -> dict:
    end = time.monotonic() + 10
    while (s := client.get("/api/update").json())["running"]:
        assert time.monotonic() < end
        time.sleep(0.02)
    return s


def test_manual_update_runs_once_and_has_a_pause(site):
    make, calls = site
    now = [IN_WINDOW]
    with make(clock=lambda: now[0]) as c:
        h = headers(c)
        assert c.post("/api/update", content=b"{}", headers=h).status_code == 202
        s = wait(c)
        assert s["error"] is None and s["wait_seconds"] == COOLDOWN.total_seconds() and len(calls) == 1
        assert c.post("/api/update", content=b"{}", headers=h).status_code == 429
        now[0] += COOLDOWN
        assert c.post("/api/update", content=b"{}", headers=h).status_code == 202
        wait(c)
    assert len(calls) == 2


def test_manual_update_respects_the_lock_and_hides_details(site, ready):
    make, calls = site
    with make() as c, ProcessLock(ready.lock):
        c.post("/api/update", content=b"{}", headers=headers(c))
        assert "otra actualización" in wait(c)["error"]
    assert calls == []

    def fail(p):
        raise RuntimeError("detalle privado")

    with make(fail) as c:
        c.post("/api/update", content=b"{}", headers=headers(c))
        error = wait(c)["error"]
    assert "falló" in error and "privado" not in error


@pytest.mark.parametrize("path", [
    "/../secreto.txt", "/%2e%2e/secreto.txt", "/..%2fsecreto.txt", "/..%5csecreto.txt", "/C:/Windows/win.ini",
])
def test_files_outside_the_web_folder_are_not_served(client, path):
    r = client.get(path)
    assert r.status_code == 404 and r.text != "no"


def test_errors_are_clear_and_do_not_show_details(client, ready):
    assert client.get("/api/matches/x-y").status_code == 404
    assert client.get("/api/teams/leeds").status_code == 404
    pointer = (ready.models / "current.json").read_bytes()
    (ready.models / "current.json").unlink()
    r = client.get("/api/home")
    assert r.status_code == 503 and r.json() == {"error": "Todavía no hay un modelo activo"}
    # La página de estado debe funcionar aunque falte el modelo.
    assert client.get("/api/status").json()["model"]["ok"] is False
    (ready.models / "current.json").write_bytes(pointer)
    (ready.operational / "season.json").unlink()
    r = client.get("/api/home")
    assert r.status_code == 503 and r.json() == {"error": "Falta actualizar la temporada actual"}
    (ready.operational / "season.json").write_text("{", encoding="utf-8")
    r = client.get("/api/home")
    assert r.status_code == 500 and r.json() == {"error": "Error interno"}


def test_modified_history_is_reported(client, ready):
    save(ready, at(IN_WINDOW))
    f = open_ledger(ready).file
    f.write_bytes(f.read_bytes().replace(b"arsenal", b"fulham!"))
    r = client.get("/api/history")
    assert r.status_code == 503 and "no es válido" in r.json()["error"]


def test_reading_never_changes_files(client, ready):
    def snapshot():
        return {p: p.read_bytes() for p in ready.home.rglob("*") if p.is_file()}

    before = snapshot()
    for path in ("/", "/api/home", "/api/history", "/api/status", "/api/calendar", "/api/forecasts", "/api/table",
                 "/api/teams", "/api/performance", "/api/update", "/api/session", "/api/matches/arsenal-chelsea"):
        assert client.get(path).status_code == 200, path
    assert snapshot() == before
