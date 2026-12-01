"""Proyecto de prueba con datos inventados. Nunca usa internet ni las carpetas reales."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import httpx

from plp.data.builds import publish
from plp.data.reconcile import Match, Result
from plp.data.teams import Teams
from plp.evaluation import protocol as protocol_module
from plp.fsio import read_json, write_json
from plp.live import production
from plp.live.credits import CreditLedger
from plp.live.forecast import Forecaster, model_cutoff
from plp.live.oddsapi import OddsApi
from plp.live.season import FDO
from plp.live.tick import Context
from plp.paths import PROJECT, Paths
from plp.secrets import Secret

UTC = timezone.utc
DAY = date(2026, 12, 5)                                # Sábado, en horario de invierno
DECISION = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
IN_WINDOW = DECISION - timedelta(minutes=30)
CLUBS = ("arsenal", "chelsea", "everton", "fulham", "brighton", "manutd", "newcastle", "forest")
NAMES = {"arsenal": "Arsenal", "chelsea": "Chelsea", "everton": "Everton", "fulham": "Fulham",
         "brighton": "Brighton and Hove Albion", "manutd": "Manchester United", "newcastle": "Newcastle United",
         "forest": "Nottingham Forest"}
FAKE_KEY = "clave" + "falsa" * 5
PROTOCOL = protocol_module.load()


def at(when: datetime) -> Callable[[], datetime]:
    return lambda: when


class Clock:
    """Reloj que se puede mover durante una prueba."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def played(day: date, home: str, away: str, hg: int, ag: int, league: str = "PL", season: str = "2023-24") -> Match:
    return Match(league, season, day, home, away, hg, ag, ("openfootball", "wikipedia"), ("openfootball",))


def history() -> list[Match]:
    pairs = [(h, a) for h in CLUBS for a in CLUBS if h != a]
    start = date(2023, 9, 2)
    return [played(start + timedelta(days=4 * i), h, a, (i * 7) % 4, (i * 5) % 3) for i, (h, a) in enumerate(pairs)]


def result(day: str, home: str, away: str, hg: int, ag: int) -> dict[str, Any]:
    return {"day": day, "home": home, "away": away, "home_goals": hg, "away_goals": ag,
            "kickoff": f"{day}T15:00:00+00:00", "sources": [FDO, "wikipedia"]}


def fixture(day: str, home: str, away: str, status: str = "TIMED", clock: str = "15:00") -> dict[str, Any]:
    return {"day": day, "home": home, "away": away, "kickoff": f"{day}T{clock}:00+00:00", "status": status}


def season(**changes: Any) -> dict[str, Any]:
    fetched = {"fetched_at": "2026-12-04T10:00:00+00:00", "sha256": "x", "revision": "1"}
    return {
        "season": "2026-27", "attribution": "x", "pending": [],
        "origin": {FDO: fetched, "wikipedia": fetched, "openfootball": fetched},
        "results": [
            result("2026-12-03", "arsenal", "fulham", 3, 0),    # D−2: se usa
            result("2026-12-04", "brighton", "everton", 0, 0),  # D−1: no se usa
        ],
        "fixtures": [
            fixture("2026-12-05", "arsenal", "chelsea", clock="12:30"),
            fixture("2026-12-05", "brighton", "manutd"), fixture("2026-12-05", "everton", "fulham"),
            fixture("2026-12-05", "newcastle", "forest", clock="17:30"),
            fixture("2026-12-12", "everton", "arsenal"),
        ],
        **changes,
    }


def set_season(paths: Paths, **changes: Any) -> None:
    write_json(paths.operational / "season.json", season(**changes))


def small_pilot(monkeypatch: Any, folder: Any) -> None:
    """Usa menos remuestreos para que las pruebas sean rápidas."""
    rules = {**(read_json(PROJECT / "config" / "pilot.json")), "uncertainty_samples": 8}
    write_json(folder / "pilot.json", rules)
    monkeypatch.setattr(production, "PILOT", folder / "pilot.json")


def train_model(paths: Paths, now: datetime) -> None:
    f = Forecaster(paths)
    rules = production.pilot_rules()
    model = production.train(
        PROTOCOL, read_json(production.FROZEN), rules, f.matches, model_cutoff(now), f.data_version)
    production.activate(paths, PROTOCOL, rules, model, [(x["home"], x["away"]) for x in f.fixtures()], now)


def prepare(paths: Paths, now: datetime = IN_WINDOW) -> Paths:
    shutil.copytree(PROJECT / "config", paths.config, ignore=shutil.ignore_patterns("local.properties"))
    publish(paths, Result(matches=history()), ["x"])
    set_season(paths)
    train_model(paths, now)
    return paths


# The Odds API

def odds_event(home: str, away: str, kickoff: str, updated: datetime, books: int = 6) -> dict[str, Any]:
    """Cuotas inventadas. La primera casa es la que se muestra."""
    h, a = NAMES[home], NAMES[away]
    stamp = updated.isoformat().replace("+00:00", "Z")

    def market(key: str, outcomes: list[dict[str, Any]]) -> dict[str, Any]:
        return {"key": key, "last_update": stamp, "outcomes": outcomes}

    markets = [
        market("h2h", [{"name": h, "price": 2.5}, {"name": a, "price": 2.9}, {"name": "Draw", "price": 3.4}]),
        market("totals", [{"name": "Over", "price": 1.95, "point": 2.5}, {"name": "Under", "price": 1.9, "point": 2.5}]),
        market("spreads", [{"name": h, "price": 2.15, "point": -0.25}, {"name": a, "price": 1.75, "point": 0.25}]),
        market("h2h_lay", [{"name": h, "price": 9.0}, {"name": a, "price": 9.0}, {"name": "Draw", "price": 9.0}]),
    ]
    return {
        "id": f"{home}-{away}", "commence_time": kickoff.replace("+00:00", "Z"), "home_team": h, "away_team": a,
        "bookmakers": [{"key": "pinnacle" if i == 0 else f"casa{i}", "markets": markets} for i in range(books)],
    }


class FakeOdds:
    """Servidor inventado. Las pruebas usan el cliente y el control de créditos reales."""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self.clock = clock
        self.used = 9
        self.requests: list[str] = []
        self.fixtures = season()["fixtures"]
        self.fail: Any = None
        self.body: bytes | None = None
        self.after_events: Callable[[], None] | None = None

    def _handle(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[1]
        self.requests.append(name)
        cost = 0
        if name == "odds":
            if self.fail is not None:
                raise self.fail
            cost = 3
            self.used += cost
        events = [odds_event(f["home"], f["away"], f["kickoff"], self.clock()) for f in self.fixtures]
        body = json.dumps(events).encode() if name == "events" or self.body is None else self.body
        if name == "events" and self.after_events:
            self.after_events()
        return httpx.Response(200, content=body, headers={
            "x-requests-used": str(self.used), "x-requests-remaining": str(500 - self.used),
            "x-requests-last": str(cost)})

    def client(self, credits: CreditLedger) -> OddsApi:
        transport = httpx.MockTransport(self._handle)
        return OddsApi(Secret(FAKE_KEY), credits, httpx.Client(transport=transport), now=self.clock,
                       sleep=lambda s: None)

    @property
    def paid(self) -> int:
        return self.requests.count("odds")


def context(clock: Callable[[], datetime], odds: FakeOdds, refresh: Callable[[Paths], None]) -> Context:
    return Context(clock, refresh, odds.client)


def team_config(paths: Paths) -> Teams:
    return Teams.load(paths.config)
