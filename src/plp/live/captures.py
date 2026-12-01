"""Capturas piloto de cuotas. Cada objetivo tiene un solo intento con costo.

El historial registra el inicio ANTES de la consulta. Si la PC se apaga, el intento cuenta como interrumpido y no se
repite. Las capturas perdidas se registran y nunca se completan después.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Protocol as TypingProtocol, Sequence

from plp.data.rawstore import RawStore
from plp.data.teams import Teams
from plp.live.credits import PROJECT_LIMIT, TEST_LIMIT, CreditLedger, CreditsBlocked, month_of
from plp.live.ledger import Ledger
from plp.live.oddsapi import ODDS_COST, OddsApiError, Reply
from plp.markets.odds import CaptureError, Consensus, MatchOdds, consensus, parse_capture
from plp.secrets import MissingSecret
from plp.sources.parsers import LONDON

# Las capturas anteriores no cuentan como perdidas: todavía no existía el piloto.
PILOT_START = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Api(TypingProtocol):
    def events(self) -> Reply: ...
    def odds(self, purpose: str) -> Reply: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class Target:
    purpose: str
    # Fecha de los partidos (decisión) u hora de inicio en UTC (referencia).
    value: str
    start: datetime
    end: datetime

    @property
    def id(self) -> str:
        return f"{self.purpose}:{self.value}"


def _london(day: date, clock: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(clock), LONDON).astimezone(timezone.utc)


def targets(fixtures: Sequence[dict[str, Any]], rules: dict[str, Any]) -> list[Target]:
    """Objetivos de los partidos con hora confirmada, sin repetir."""
    first, last = rules["capture_window"]
    before, until = rules["reference_window_minutes"]
    out: dict[str, Target] = {}
    for f in fixtures:
        day, kickoff = date.fromisoformat(f["day"]), datetime.fromisoformat(f["kickoff"])
        eve = day - timedelta(days=1)
        for t in (
            Target("decision", f["day"], _london(eve, first), _london(eve, last)),
            Target("reference", kickoff.isoformat(), kickoff - timedelta(minutes=before),
                   kickoff - timedelta(minutes=until)),
        ):
            out[t.id] = t
    # Si coinciden, primero va la decisión.
    return sorted(out.values(), key=lambda t: (t.start, t.purpose, t.value))


def summarize(match: MatchOdds, live: dict[str, Any], book: str) -> dict[str, Any]:
    """Probabilidades del mercado y cuotas de la casa que se muestra."""
    def view(c: Consensus | None) -> dict[str, Any] | None:
        return None if c is None else {
            "line": c.line, "probabilities": list(c.probabilities), "books": len(c.books),
            "oldest": c.oldest.isoformat(),
        }

    return {
        "day": match.day, "kickoff": match.kickoff.isoformat(),
        "market": {k: view(consensus(match, k, live)) for k in ("h2h", "totals", "spreads")},
        "book": book,
        "quotes": [
            {"market": q.market, "line": q.line, "prices": list(q.prices), "updated": q.updated.isoformat()}
            for q in match.quotes if q.book == book
        ],
        "rejected": dict(match.rejected),
    }


class Capturer:
    """Debe usarse dentro del bloqueo entre procesos."""

    def __init__(
        self, store: RawStore, ledger: Ledger, credits: CreditLedger, api: Callable[[], Api],
        clock: Callable[[], datetime], teams: Teams, live: dict[str, Any], rules: dict[str, Any],
    ) -> None:
        self._store, self._ledger, self._credits, self._api = store, ledger, credits, api
        self._clock, self._teams, self._live, self._rules = clock, teams, live, rules

    def run(self, pending: Sequence[dict[str, Any]], played: Sequence[dict[str, Any]] = ()) -> Counter[str]:
        """`pending` son los partidos por jugar. `played` solo sirve para registrar lo que se perdió."""
        done: Counter[str] = Counter()
        self._close_interrupted(done)
        confirmed = [f for f in pending if f["status"] == "TIMED"]
        for target in targets(confirmed, self._rules):
            if target.start <= self._clock() < target.end and target.id not in self.started():
                done[self._capture(target, confirmed)] += 1
        # Un partido en curso o terminado también pudo perder sus capturas.
        valid = [f for f in [*pending, *played]
                 if f.get("status") not in ("SCHEDULED", "POSTPONED", "CANCELLED")]
        self._record_missed(targets(valid, self._rules), done)
        return done

    def started(self) -> set[str]:
        return {r["data"]["target"] for r in self._ledger.read()
                if r["kind"] in ("capture_started", "capture_missed")}

    def _close_interrupted(self, done: Counter[str]) -> None:
        records = self._ledger.read()
        finished = {r["data"]["target"] for r in records if r["kind"] in ("capture", "capture_failed")}
        for r in records:
            if r["kind"] == "capture_started" and r["data"]["target"] not in finished:
                self._fail(r["data"]["target"], r["data"]["purpose"], "La captura se interrumpió; no se repite")
                done["failed"] += 1

    def _record_missed(self, all_targets: Sequence[Target], done: Counter[str]) -> None:
        known = self.started()
        for t in all_targets:
            if t.id not in known and PILOT_START <= t.end <= self._clock():
                self._ledger.append("capture_missed", {
                    "target": t.id, "purpose": t.purpose, "reason": "No se ejecutó durante su horario",
                }, self._clock())
                done["missed"] += 1

    def _reserved_for_decisions(self, fixtures: Sequence[dict[str, Any]], now: datetime) -> int:
        """Créditos apartados para las decisiones que faltan este mes."""
        started = self.started()
        return ODDS_COST * sum(
            t.purpose == "decision" and t.id not in started and now < t.end and month_of(t.start) == month_of(now)
            for t in targets(fixtures, self._rules))

    def _check_reference_budget(self, fixtures: Sequence[dict[str, Any]]) -> None:
        now = self._clock()
        month = month_of(now)
        tests = max(0, TEST_LIMIT - self._credits.spent(month, "test"))
        needed = self._credits.spent(month) + ODDS_COST + tests + self._reserved_for_decisions(fixtures, now)
        if needed > PROJECT_LIMIT:
            raise CreditsBlocked("Los créditos que quedan están apartados para las decisiones del mes")

    def _capture(self, target: Target, fixtures: Sequence[dict[str, Any]]) -> str:
        self._ledger.append("capture_started", {"target": target.id, "purpose": target.purpose}, self._clock())
        api: Api | None = None
        try:
            if target.purpose == "reference":
                self._check_reference_budget(fixtures)
            api = self._api()
            self._confirm_event(api, target)
            if self._clock() >= target.end:
                raise CaptureError("Terminó el horario antes de pedir las cuotas")
            reply = api.odds(target.purpose)
        except (OddsApiError, CreditsBlocked, MissingSecret, CaptureError) as e:
            # Estos mensajes no incluyen claves ni URLs.
            self._fail(target.id, target.purpose, str(e))
            return "failed"
        finally:
            if api is not None:
                api.close()
        # Primero se guarda el original: el análisis se puede repetir sin costo.
        entry = self._store.save("the-odds-api", "odds.json", reply.public_url, reply.body,
                                 fetched_at=reply.received_at)
        try:
            matches = parse_capture(reply.body, reply.received_at, self._teams, self._live)
        except CaptureError as e:
            self._fail(target.id, target.purpose, str(e), entry.sha256)
            return "failed"
        self._ledger.append("capture", {
            "target": target.id, "purpose": target.purpose, "requested": reply.requested_at.isoformat(),
            "received": reply.received_at.isoformat(), "sha256": entry.sha256,
            "cost": reply.usage.last if reply.usage else None,
            "matches": {
                f"{m.home}-{m.away}": summarize(m, self._live, self._rules["display_book"]) for m in matches},
        }, self._clock())
        return "captured"

    def _confirm_event(self, api: Api, target: Target) -> None:
        """Comprueba sin costo que The Odds API tenga algún partido de este objetivo."""
        try:
            kickoffs = [datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
                        for e in json.loads(api.events().body)]
            days = {k.astimezone(LONDON).date().isoformat() for k in kickoffs}
            times = {k.astimezone(timezone.utc).isoformat() for k in kickoffs}
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            raise CaptureError(f"El calendario de cuotas no tiene el formato esperado: {type(e).__name__}") from None
        if target.value not in (days if target.purpose == "decision" else times):
            raise CaptureError("The Odds API no tiene un partido con esa fecha u hora")

    def _fail(self, target: str, purpose: str, reason: str, raw: str | None = None) -> None:
        self._ledger.append("capture_failed", {
            "target": target, "purpose": purpose, "reason": reason, "sha256": raw}, self._clock())


# Consulta del historial

def match_captures(records: Sequence[dict[str, Any]], home: str, away: str, day: str) -> list[dict[str, Any]]:
    """Capturas de un partido en esa fecha, en orden."""
    out = []
    for r in records:
        if r["kind"] == "capture":
            m = r["data"]["matches"].get(f"{home}-{away}")
            # Un registro de otra fecha podría ser anterior a un aplazamiento.
            if m is not None and m["day"] == day:
                out.append({"received": r["data"]["received"], "purpose": r["data"]["purpose"],
                            "target": r["data"]["target"], "sha256": r["data"]["sha256"], **m})
    return out


def decision_capture(
    records: Sequence[dict[str, Any]], home: str, away: str, day: str, decision: datetime
) -> dict[str, Any] | None:
    """Captura de la decisión de ese día. Solo se acepta si llegó antes de la hora límite."""
    found = [c for c in match_captures(records, home, away, day)
             if c["target"] == f"decision:{day}" and datetime.fromisoformat(c["received"]) < decision]
    return found[-1] if found else None


def quoted_options(capture: dict[str, Any] | None) -> list[tuple[str, str, float | None]]:
    """Opciones con cuota de la casa mostrada. Cada lado del hándicap usa su propia línea."""
    out: list[tuple[str, str, float | None]] = []
    for q in capture["quotes"] if capture else ():
        if q["market"] == "h2h":
            out += [("h2h", s, None) for s in ("home", "draw", "away")]
        elif q["market"] == "totals":
            out += [("totals", s, q["line"]) for s in ("over", "under")]
        else:
            out += [("spreads", "home", q["line"]), ("spreads", "away", -q["line"] + 0.0)]
    return out


def option_prices(capture: dict[str, Any] | None) -> dict[tuple[str, str, float | None], dict[str, Any]]:
    out = {}
    if capture is not None:
        options = iter(quoted_options(capture))
        for q in capture["quotes"]:
            for price in q["prices"]:
                out[next(options)] = {"book": capture["book"], "odds": price, "updated": q["updated"],
                                      "received": capture["received"]}
    return out
