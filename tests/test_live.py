"""Capturas, créditos apartados, revisión automática y recuperación. Todos los datos son inventados."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import httpx
import pytest

from helpers import (
    DAY, DECISION, FAKE_KEY, IN_WINDOW, PROTOCOL, UTC, Clock, FakeOdds, at, context, fixture, prepare, result,
    season, set_season, small_pilot, team_config,
)
from plp.api.service import Service
from plp.data.rawstore import RawStore
from plp.fsio import read_json, write_json
from plp.live import production
from plp.live import tick as T
from plp.live.captures import Capturer, decision_capture, option_prices, quoted_options, targets
from plp.live.credits import PROJECT_LIMIT, CreditLedger, Usage, read_summary
from plp.live.forecast import open_ledger
from plp.live.season import SeasonError
from plp.markets.settlement import Settlement
from plp.sources.http import FetchError

RULES = production.pilot_rules()


@pytest.fixture
def ready(paths, monkeypatch, tmp_path):
    small_pilot(monkeypatch, tmp_path)
    # Las pruebas usan una temporada inventada y no cruzan los originales.
    monkeypatch.setattr(T, "rebuild", lambda p, teams: read_json(p.operational / "season.json"))
    return prepare(paths)


class World:
    def __init__(self, paths, now: datetime) -> None:
        self.paths, self.clock = paths, Clock(now)
        self.odds = FakeOdds(self.clock)
        self.refreshes: list[datetime] = []
        self.refresh_error: Exception | None = None

    def refresh(self, paths) -> None:
        self.refreshes.append(self.clock())
        if self.refresh_error:
            raise self.refresh_error

    def tick(self, when: datetime | None = None, **kwargs) -> dict:
        if when is not None:
            self.clock.now = when
        return T.run_tick(self.paths, context(self.clock, self.odds, self.refresh), **kwargs)

    def records(self, kind: str) -> list[dict]:
        return [r["data"] for r in open_ledger(self.paths).read() if r["kind"] == kind]

    def credits(self) -> CreditLedger:
        return CreditLedger(self.paths.live / "credits.sqlite")

    def capturer(self) -> Capturer:
        credits = self.credits()
        return Capturer(
            RawStore(self.paths.live / "raw"), open_ledger(self.paths), credits,
            lambda: self.odds.client(credits), self.clock, team_config(self.paths), PROTOCOL["live"], RULES)

    def steps(self) -> dict:
        return read_json(self.paths.live / "status.json")["steps"]


@pytest.fixture
def world(ready):
    return World(ready, IN_WINDOW)


# Horarios

def test_capture_times_follow_london_clock_changes():
    def window(day: str):
        t = next(t for t in targets([fixture(day, "arsenal", "chelsea")], RULES) if t.purpose == "decision")
        return t.start, t.end

    assert window("2026-12-05") == (
        datetime(2026, 12, 4, 17, 0, tzinfo=UTC), datetime(2026, 12, 4, 17, 55, tzinfo=UTC))
    # El reloj británico cambia el 28/03/2027.
    assert window("2027-03-28")[0] == datetime(2027, 3, 27, 17, 0, tzinfo=UTC)
    assert window("2027-03-29")[0] == datetime(2027, 3, 28, 16, 0, tzinfo=UTC)


def test_one_target_per_day_and_per_kickoff():
    t = targets(season()["fixtures"], RULES)
    assert [x.value for x in t if x.purpose == "decision"] == ["2026-12-05", "2026-12-12"]
    references = [x for x in t if x.purpose == "reference"]
    assert len(references) == 4       # Dos partidos del sábado empiezan a las 15:00
    first = references[0]
    assert (first.start, first.end) == (
        datetime(2026, 12, 5, 12, 15, tzinfo=UTC), datetime(2026, 12, 5, 12, 25, tzinfo=UTC))


# Capturas

def test_decision_capture_and_forecast_use_the_same_odds(world):
    world.tick()
    capture = world.records("capture")[0]
    assert capture["target"] == "decision:2026-12-05" and capture["cost"] == 3
    assert world.odds.paid == 1 and world.credits().spent("2026-12") == 3
    saved = world.records("forecast")
    assert len(saved) == 4
    price = saved[0]["price"]
    assert price["sha256"] == capture["sha256"] and price["book"] == "pinnacle"
    assert datetime.fromisoformat(price["received"]) < DECISION
    assert price["market"]["h2h"]["books"] == 6 and price["market"]["spreads"]["line"] == -0.25
    keys = {o["key"] for o in saved[0]["prediction"]["options"]}
    assert {"spreads:home:-0.25", "spreads:away:+0.25"} <= keys
    # El original está guardado y no contiene la clave.
    store = RawStore(world.paths.live / "raw")
    entry = store.latest("the-odds-api", "odds.json")
    assert store.read(entry) and "apiKey" not in entry.url


def test_each_target_is_paid_only_once(world):
    for minutes in (0, 5, 10):
        world.tick(IN_WINDOW + timedelta(minutes=minutes))
    assert world.odds.paid == 1


@pytest.mark.parametrize("offset, paid", [(-1, 0), (0, 1), (55 * 60 - 1, 1), (55 * 60, 0)])
def test_decision_window_limits_are_exact(world, offset, paid):
    start = datetime(2026, 12, 4, 17, 0, tzinfo=UTC)
    world.tick(start + timedelta(seconds=offset))
    assert world.odds.paid == paid


def test_failed_paid_request_is_not_repeated_and_keeps_the_cost(world):
    world.odds.fail = httpx.ReadTimeout("sin respuesta")
    world.tick()
    world.odds.fail = None
    world.tick(IN_WINDOW + timedelta(minutes=5))
    assert world.odds.paid == 1 and world.credits().spent("2026-12") == 3
    assert world.records("capture") == [] and len(world.records("capture_failed")) == 1
    # El pronóstico se guarda sin cuota, en lugar de inventarla.
    assert all(f["price"] is None for f in world.records("forecast"))


def test_power_cut_during_a_capture_is_not_paid_again(world):
    ledger = open_ledger(world.paths)
    ledger.append("capture_started", {"target": "decision:2026-12-05", "purpose": "decision"}, IN_WINDOW)
    for _ in range(2):
        world.tick()
    assert world.odds.paid == 0
    failed = world.records("capture_failed")
    assert len(failed) == 1 and "interrumpió" in failed[0]["reason"]


def test_unexpected_error_after_starting_is_not_paid_again(world):
    # Un error inesperado deja la captura sin cerrar. La siguiente revisión la cierra sin repetirla.
    world.odds.fail = RuntimeError("inesperado")
    world.tick()
    assert world.steps()["captures"]["error"] == "Error inesperado: RuntimeError"
    world.odds.fail = None
    world.tick(IN_WINDOW + timedelta(minutes=5))
    assert world.odds.paid == 1 and "interrumpió" in world.records("capture_failed")[0]["reason"]
    assert world.credits().spent("2026-12") == 3


def test_late_events_response_prevents_a_paid_request(world):
    def late():
        world.clock.now = datetime(2026, 12, 4, 17, 55, tzinfo=UTC)

    world.odds.after_events = late
    world.tick()
    assert world.odds.paid == 0 and "Terminó el horario" in world.records("capture_failed")[0]["reason"]


def test_no_credits_are_spent_if_the_event_is_missing(world):
    world.odds.fixtures = [fixture("2026-12-12", "everton", "arsenal")]
    world.tick()
    assert world.odds.paid == 0 and "no tiene un partido" in world.records("capture_failed")[0]["reason"]


def test_invalid_response_keeps_the_original(world):
    world.odds.body = b'{"error": "x"}'
    world.tick()
    failed = world.records("capture_failed")[0]
    entry = RawStore(world.paths.live / "raw").latest("the-odds-api", "odds.json")
    assert failed["sha256"] == entry.sha256 and world.credits().spent("2026-12") == 3


def test_missed_captures_are_recorded_once_and_never_filled(world):
    after = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
    for _ in range(2):
        world.tick(after)
    missed = [m["target"] for m in world.records("capture_missed")]
    assert missed.count("decision:2026-12-05") == 1
    assert sum(t.startswith("reference:2026-12-05") for t in missed) == 3
    # También se registran las de los dos partidos que ya se jugaron.
    assert len(missed) == len(set(missed)) == 8
    assert world.odds.paid == 0 and world.records("capture") == []


def test_captures_missed_before_the_result_arrives_are_also_recorded(world):
    done = [{**result("2026-12-05", "arsenal", "chelsea", 1, 0), "kickoff": "2026-12-05T12:30:00+00:00"}]
    set_season(world.paths, results=[*season()["results"], *done], fixtures=[])
    world.tick(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    missed = [m["target"] for m in world.records("capture_missed")]
    assert "decision:2026-12-05" in missed and "reference:2026-12-05T12:30:00+00:00" in missed


@pytest.mark.parametrize("status", ["SCHEDULED", "POSTPONED", "CANCELLED"])
def test_unconfirmed_matches_are_neither_captured_nor_missed(world, status):
    set_season(world.paths, fixtures=[fixture("2026-12-05", "arsenal", "chelsea", status)], results=[])
    world.tick()
    world.tick(datetime(2026, 12, 5, 20, 0, tzinfo=UTC))
    assert world.odds.paid == 0
    assert "decision:2026-12-05" not in [m["target"] for m in world.records("capture_missed")]


def spend(world, amount: int, when: datetime) -> None:
    ledger = world.credits()
    n = ledger.reserve(amount, "decision", Usage(world.odds.used, 500 - world.odds.used, 0, when), when)
    world.odds.used += amount
    ledger.finish(n, "ok", Usage(world.odds.used, 500 - world.odds.used, amount, when), when)


def test_reference_captures_leave_credits_for_decisions_and_tests(world):
    kickoff = datetime(2026, 12, 5, 12, 20, tzinfo=UTC)
    # Quedan la decisión del 12/12 (3 créditos), las pruebas (10) y esta referencia (3).
    spend(world, PROJECT_LIMIT - 16, kickoff - timedelta(hours=1))
    world.tick(kickoff)
    assert world.odds.paid == 1
    world.tick(datetime(2026, 12, 5, 14, 50, tzinfo=UTC))
    assert world.odds.paid == 1
    assert "apartados" in world.records("capture_failed")[-1]["reason"]
    # La decisión sí puede usar los créditos que se apartaron.
    world.tick(datetime(2026, 12, 11, 17, 30, tzinfo=UTC))
    assert world.odds.paid == 2 and world.credits().spent("2026-12") <= PROJECT_LIMIT


def test_decisions_next_month_are_not_reserved(world):
    fixtures = [fixture("2026-12-20", "arsenal", "chelsea"), fixture("2027-01-01", "everton", "fulham"),
                fixture("2027-01-02", "brighton", "forest")]
    # La decisión del 01/01 es el 31/12, así que pertenece a diciembre.
    assert world.capturer()._reserved_for_decisions(fixtures, IN_WINDOW) == 6


def test_account_limit_stops_captures_but_not_forecasts(world):
    world.odds.used = 438
    world.tick()
    assert world.odds.paid == 0 and "440" in world.records("capture_failed")[0]["reason"]
    assert len(world.records("forecast")) == 4


def test_late_or_other_day_captures_are_not_used(world):
    world.tick()
    records = open_ledger(world.paths).read()
    args = (records, "arsenal", "chelsea")
    assert decision_capture(*args, "2026-12-05", DECISION) is not None
    assert decision_capture(*args, "2026-12-05", IN_WINDOW) is None       # Debe llegar antes del cierre
    assert decision_capture(*args, "2026-12-06", DECISION) is None
    # Una captura de referencia no puede ser el precio de la decisión.
    world.tick(datetime(2026, 12, 5, 12, 20, tzinfo=UTC))
    found = decision_capture(open_ledger(world.paths).read(), "arsenal", "chelsea", "2026-12-05",
                             DECISION + timedelta(days=9))
    assert found["purpose"] == "decision"


def test_options_and_prices_match(world):
    world.tick()
    capture = world.records("forecast")[0]["price"]
    prices = option_prices(capture)
    assert list(prices) == quoted_options(capture) and len(prices) == 7
    assert prices["h2h", "home", None]["odds"] == 2.5 and prices["h2h", "draw", None]["odds"] == 3.4
    assert prices["spreads", "away", 0.25]["odds"] == 1.75
    assert option_prices(None) == {} and quoted_options(None) == []


# Valor y vistas

def test_value_uses_the_saved_price_and_full_settlement(world):
    world.tick()
    m = Service(world.paths, at(DECISION + timedelta(hours=1))).match("arsenal-chelsea")
    assert m["state"] == "saved" and len(m["captures"]) == 1 and m["bet"] is None
    for o in m["prediction"]["options"]:
        if o["price"] is None:
            assert o["value"] is None and not o["simulated"]
            continue
        s = Settlement(o["won"], o["returned"], o["lost"])
        assert o["value"] == pytest.approx(s.profit(o["price"]["odds"]))
        assert o["simulated"] == (o["price"]["odds"] >= o["minimum_odds"] - 1e-12)


def test_old_preview_prices_are_shown_without_value(world):
    world.odds.fixtures.append(fixture("2026-12-06", "fulham", "brighton"))
    set_season(world.paths, fixtures=world.odds.fixtures)
    world.tick()

    def home_option(now):
        p = Service(world.paths, at(now)).match("fulham-brighton")
        return p["state"], next(o for o in p["prediction"]["options"] if o["key"] == "h2h:home")

    state, fresh = home_option(IN_WINDOW + timedelta(hours=2))
    assert state == "preview" and fresh["price"]["odds"] == 2.5 and fresh["value"] is not None
    _, old = home_option(IN_WINDOW + timedelta(hours=2, seconds=1))
    assert old["price"]["odds"] == 2.5 and old["value"] is None and not old["simulated"]


def test_history_shows_failed_and_missed_captures(world):
    world.odds.fail = httpx.ConnectError("x")
    world.tick()
    world.tick(datetime(2026, 12, 5, 20, 0, tzinfo=UTC))
    h = Service(world.paths, world.clock).history()
    # Tres horarios del sábado, más las decisiones y referencias de los dos partidos ya jugados.
    assert h["capture_counts"] == {"captured": 0, "failed": 1, "missed": 7}
    s = Service(world.paths, world.clock).status()
    assert s["captures"]["total_problems"] == 8 and s["credits"]["spent"] == 3
    assert read_summary(world.paths.live / "credits.sqlite", "2026-12")["by_purpose"]["decision"] == 3


# Revisión automática

def test_refresh_schedule(ready):
    state = T.State(ready)
    noon = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    data = season(fixtures=[fixture("2026-12-05", "arsenal", "chelsea")])
    assert T.refresh_due(None, state, noon)
    state.set("refresh_tried", noon)
    state.set("refresh_ok", noon)
    assert not T.refresh_due(data, state, noon + timedelta(hours=11, minutes=59))
    assert T.refresh_due(data, state, noon + timedelta(hours=12))
    # Antes de un cierre se actualiza si los datos tienen más de 2 horas.
    start = DECISION - timedelta(hours=1, minutes=45)
    for age, due in ((timedelta(hours=1), False), (timedelta(hours=3), True)):
        state.set("refresh_tried", start - age)
        state.set("refresh_ok", start - age)
        assert T.refresh_due(data, state, start) is due
    # Después de un partido, se revisa cada hora hasta tener el resultado.
    end = datetime(2026, 12, 5, 17, 30, tzinfo=UTC)
    for age, due in ((timedelta(minutes=59), False), (timedelta(hours=1), True)):
        state.set("refresh_tried", end - age)
        state.set("refresh_ok", end - age)
        assert T.refresh_due(data, state, end) is due
        assert not T.refresh_due(data, state, end - timedelta(minutes=1)) or due


def test_failed_refresh_is_retried_later_and_other_steps_continue(world):
    world.refresh_error = FetchError("sin conexión")
    start = DECISION - timedelta(minutes=50)
    world.tick(start)
    steps = world.steps()
    assert steps["season"]["ok"] is False and steps["season"]["error"] == "sin conexión"
    assert steps["captures"]["ok"] and steps["forecasts"]["ok"] and len(world.records("forecast")) == 4
    world.tick(start + timedelta(minutes=5))
    assert len(world.refreshes) == 1
    world.refresh_error = None
    world.tick(start + timedelta(minutes=30))
    assert len(world.refreshes) == 2 and world.steps()["season"]["ok"]


def test_failed_quality_check_keeps_the_previous_season(world, monkeypatch):
    before = (world.paths.operational / "season.json").read_bytes()

    def fail(paths, teams):
        raise SeasonError("El calendario no está completo")

    monkeypatch.setattr(T, "rebuild", fail)
    world.tick(force=True)
    assert world.steps()["season"]["error"] == "El calendario no está completo"
    assert (world.paths.operational / "season.json").read_bytes() == before


def test_model_is_updated_once_per_day_or_when_results_change(world):
    def active():
        return read_json(world.paths.models / "current.json")["active"]

    first = active()
    world.tick()
    assert active() == first
    world.tick(IN_WINDOW + timedelta(days=1))
    second = active()
    assert second != first and read_json(world.paths.models / "current.json")["previous"] == first
    set_season(world.paths, results=[result("2026-12-03", "arsenal", "fulham", 2, 0), season()["results"][1]])
    world.tick()
    assert active() not in (first, second)


def test_rollback_survives_updates_and_is_visible(world):
    first = read_json(world.paths.models / "current.json")["active"]
    world.tick(IN_WINDOW + timedelta(days=1))
    production.rollback(world.paths, PROTOCOL)
    world.tick(IN_WINDOW + timedelta(days=7))
    assert read_json(world.paths.models / "current.json")["active"] == first
    saved = world.records("forecast")[-1]
    assert saved["day"] == "2026-12-12" and "Se usa una versión anterior del modelo" in saved["problems"]
    assert Service(world.paths, world.clock).status()["model"]["pinned"] is True


def test_damaged_model_is_not_replaced_silently(world):
    pointer = read_json(world.paths.models / "current.json")
    f = world.paths.models / f"{pointer['active']}.json"
    write_json(f, {**read_json(f), "cutoff": "2026-01-01"})
    world.tick()
    assert "cambió" in world.steps()["model"]["error"]
    assert read_json(world.paths.models / "current.json") == pointer
    # Sin un modelo válido no se guarda ningún pronóstico, pero la captura sí se hace.
    assert world.records("forecast") == [] and len(world.records("capture")) == 1


def test_manual_update_never_captures_outside_the_schedule(world):
    world.tick(datetime(2026, 12, 4, 12, 0, tzinfo=UTC), force=True)
    assert len(world.refreshes) == 1 and world.odds.requests == []
    world.tick(IN_WINDOW, force=True)
    world.tick(IN_WINDOW + timedelta(minutes=5), force=True)
    assert world.odds.paid == 1


def test_corrupt_history_stops_captures_before_paying(world):
    world.tick(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    open_ledger(world.paths).append("prueba", {"x": 1}, IN_WINDOW)
    f = open_ledger(world.paths).file
    f.write_bytes(f.read_bytes().replace(b'"x":1', b'"x":2'))
    world.tick(IN_WINDOW)
    assert world.odds.requests == [] and "historial" in world.steps()["captures"]["error"]


def test_errors_and_logs_never_include_the_key(world, caplog):
    caplog.set_level(logging.DEBUG)
    world.odds.fail = RuntimeError(f"https://example.com/?apiKey={FAKE_KEY}")
    world.refresh_error = ValueError(FAKE_KEY)
    world.tick(force=True)
    assert FAKE_KEY not in caplog.text
    for f in world.paths.home.rglob("*"):
        if f.is_file():
            assert FAKE_KEY.encode() not in f.read_bytes(), f.name


def test_whole_weekend_with_the_pc_on(world):
    """Revisa cada 5 minutos alrededor del cierre y de los partidos, incluidos los resultados."""
    now = datetime(2026, 12, 4, 16, 45, tzinfo=UTC)
    while now < datetime(2026, 12, 5, 21, 30, tzinfo=UTC):
        if now == datetime(2026, 12, 4, 18, 10, tzinfo=UTC):
            now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
        if now == datetime(2026, 12, 5, 21, 0, tzinfo=UTC):
            games = season()["fixtures"][:4]
            done = [{**result(g["day"], g["home"], g["away"], 1, 0), "kickoff": g["kickoff"]} for g in games]
            set_season(world.paths, results=[*season()["results"], *done], fixtures=season()["fixtures"][4:])
        world.tick(now)
        now += timedelta(minutes=5)
    # Una decisión y tres horarios de inicio.
    assert world.odds.paid == 4 and world.credits().spent("2026-12") == 12
    assert len(world.records("forecast")) == 4 and len(world.records("result")) == 4
    missed = [m["day"] for m in world.records("missed")]
    assert set(missed) <= {"2026-12-03", "2026-12-04"}
    assert all(s["ok"] for s in world.steps().values())
    assert len(Service(world.paths, world.clock).history()["items"]) == 4 + len(missed)


def test_state_shows_the_next_capture(world):
    world.tick(datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    following = read_json(world.paths.live / "status.json")["next_capture"]
    assert following["purpose"] == "decision" and following["start"] == "2026-12-04T17:00:00+00:00"
    # Después de una captura, se muestra la siguiente aunque ese horario no haya terminado.
    for problem in (None, httpx.ConnectError("x")):
        when = IN_WINDOW if problem is None else datetime(2026, 12, 5, 12, 20, tzinfo=UTC)
        world.odds.fail = problem
        world.tick(when)
        following = read_json(world.paths.live / "status.json")["next_capture"]
        assert datetime.fromisoformat(following["start"]) > when
    assert following["start"] == "2026-12-05T14:45:00+00:00" and DAY == date(2026, 12, 5)
