"""Créditos y cliente de The Odds API. Sin internet y con una clave falsa."""

from __future__ import annotations

import logging
import traceback
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from plp.live.credits import CreditLedger, CreditsBlocked, Usage, month_of, parse_usage
from plp.live.oddsapi import ODDS_COST, OddsApi, OddsApiError
from plp.secrets import Secret

FAKE = "clave" + "falsa" * 5
NOW = datetime(2026, 12, 10, 17, 0, tzinfo=timezone.utc)


@pytest.fixture
def ledger(paths) -> CreditLedger:
    return CreditLedger(paths.live / "credits.sqlite")


def use(used: int, last: int | None = 0, when: datetime = NOW) -> Usage:
    return Usage(used, 500 - used, last, when)


def spend(ledger: CreditLedger, cost: int, used: int, purpose: str = "decision", when: datetime = NOW) -> None:
    """Simula un gasto confirmado. `used` es el consumo oficial antes de gastar."""
    n = ledger.reserve(cost, purpose, use(used, 0, when), when)
    ledger.finish(n, "ok", use(used + cost, cost, when), when)


def test_odds_request_costs_three():
    assert ODDS_COST == 3


def test_project_limit_is_exact(ledger):
    spend(ledger, 197, 0)
    spend(ledger, 3, 197)
    with pytest.raises(CreditsBlocked, match="200"):
        ledger.reserve(1, "decision", use(200), NOW)


def test_account_limit_includes_the_other_project(ledger):
    with pytest.raises(CreditsBlocked, match="440"):
        ledger.reserve(3, "decision", use(438), NOW)
    assert ledger.spent("2026-12") == 0


def test_account_limit_is_exact(ledger):
    assert ledger.reserve(3, "decision", use(437), NOW) == 1


def test_tests_have_their_own_limit(ledger):
    for used in (0, 3, 6):
        spend(ledger, 3, used, "test")
    with pytest.raises(CreditsBlocked, match="pruebas"):
        ledger.reserve(3, "test", use(9), NOW)
    ledger.reserve(3, "decision", use(9), NOW)


def test_unanswered_attempt_keeps_the_full_reservation(ledger):
    n = ledger.reserve(3, "decision", use(10), NOW)
    assert ledger.spent("2026-12") == 3       # Cuenta aunque el programa se cierre antes de la respuesta
    ledger.finish(n, "error", None, NOW)
    assert ledger.spent("2026-12") == 3
    with pytest.raises(ValueError, match="cerrada"):
        ledger.finish(n, "ok", use(10, 0), NOW)
    # Pudo no cobrarse, así que no se bloquea si el consumo oficial no cambió.
    assert ledger.reserve(3, "decision", use(10), NOW)


def test_reservation_survives_restart(paths):
    path = paths.live / "credits.sqlite"
    CreditLedger(path).reserve(3, "decision", use(0), NOW)
    assert CreditLedger(path).spent("2026-12") == 3


def test_real_cost_replaces_the_reservation(ledger):
    n = ledger.reserve(3, "decision", use(0), NOW)
    ledger.finish(n, "ok", use(2, 2), NOW)
    assert ledger.spent("2026-12") == 2


def test_unexpected_cost_blocks_later_requests(ledger):
    n = ledger.reserve(3, "decision", use(0), NOW)
    ledger.finish(n, "ok", use(9, 9), NOW)
    assert ledger.spent("2026-12") == 9
    with pytest.raises(CreditsBlocked, match="más de lo previsto"):
        ledger.reserve(3, "decision", use(9), NOW)


@pytest.mark.parametrize("official, reason", [
    (None, "no indicó"),
    (Usage(10, 490, 0, NOW - timedelta(seconds=61)), "justo antes"),
    (Usage(10, 490, 0, NOW + timedelta(seconds=1)), "justo antes"),
    (Usage(10, 19990, 0, NOW), "plan"),
])
def test_unreliable_usage_blocks_spending(ledger, official, reason):
    with pytest.raises(CreditsBlocked, match=reason):
        ledger.reserve(3, "decision", official, NOW)
    assert ledger.spent("2026-12") == 0


def test_usage_drop_in_the_same_month_stays_blocked(ledger):
    ledger.observe(use(50))
    for _ in range(2):
        with pytest.raises(CreditsBlocked, match="bajó"):
            ledger.reserve(3, "decision", use(5), NOW)


def test_new_month_restarts_the_local_limit_but_not_the_account_limit(ledger):
    spend(ledger, 200, 0)
    january = datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    assert ledger.reserve(3, "decision", use(0, 0, january), january)
    # Si la cuenta no se reinició, su límite sigue contando.
    with pytest.raises(CreditsBlocked, match="440"):
        ledger.reserve(3, "decision", use(439, 0, january), january)


def test_clock_going_back_a_month_is_blocked(ledger):
    ledger.observe(use(10))
    november = NOW - timedelta(days=20)
    with pytest.raises(CreditsBlocked, match="reloj"):
        ledger.reserve(3, "decision", use(10, 0, november), november)


def test_month_is_utc():
    mexico = timezone(timedelta(hours=-6))
    assert month_of(datetime(2026, 12, 31, 19, 0, tzinfo=mexico)) == "2027-01"
    with pytest.raises(ValueError):
        month_of(datetime(2026, 12, 1))


@pytest.mark.parametrize("headers", [
    {}, {"x-requests-used": "6"}, {"x-requests-used": "6", "x-requests-remaining": "-1"},
    {"x-requests-used": "6.5", "x-requests-remaining": "494"}, {"x-requests-used": "", "x-requests-remaining": "1"},
])
def test_missing_or_invalid_headers_are_not_guessed(headers):
    assert parse_usage(headers, NOW) is None


# Cliente

def api(ledger, odds, events=None):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[1]
        seen.append(name)
        answer = odds if name == "odds" else events or (lambda: reply(200, 10, 0))
        return answer()

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OddsApi(Secret(FAKE), ledger, client, now=lambda: NOW, sleep=lambda s: None), seen


def reply(status: int, used: int, last: int, text: str = "[]") -> httpx.Response:
    return httpx.Response(status, text=text, headers={
        "x-requests-used": str(used), "x-requests-remaining": str(500 - used), "x-requests-last": str(last)})


def test_checks_usage_first_and_records_the_real_cost(ledger):
    client, seen = api(ledger, lambda: reply(200, 13, 3, "[1]"))
    r = client.odds("decision")
    assert seen == ["events", "odds"] and r.body == b"[1]"
    assert ledger.spent("2026-12") == 3
    assert FAKE not in r.public_url and "apiKey" not in r.public_url


def test_paid_request_is_never_retried(ledger):
    def fail():
        raise httpx.ReadTimeout("sin respuesta")

    for answer, outcome in ((fail, 3), (lambda: httpx.Response(503), 3), (lambda: httpx.Response(429), 3)):
        before = ledger.spent("2026-12")
        client, seen = api(ledger, answer)
        with pytest.raises(OddsApiError):
            client.odds("decision")
        assert seen.count("odds") == 1
        assert ledger.spent("2026-12") == before + outcome


def test_error_with_a_known_cost_uses_that_cost(ledger):
    client, _ = api(ledger, lambda: reply(422, 10, 0))
    with pytest.raises(OddsApiError, match="422"):
        client.odds("decision")
    assert ledger.spent("2026-12") == 0


def test_free_request_is_retried(ledger):
    answers = [httpx.Response(503), httpx.Response(503), reply(200, 10, 0)]
    client, seen = api(ledger, lambda: reply(200, 13, 3), lambda: answers.pop(0))
    client.odds("decision")
    assert seen == ["events", "events", "events", "odds"]


def test_no_paid_request_without_official_usage(ledger):
    client, seen = api(ledger, lambda: reply(200, 13, 3), lambda: httpx.Response(200, text="[]"))
    with pytest.raises(CreditsBlocked):
        client.odds("decision")
    assert "odds" not in seen


def test_missing_cost_keeps_the_reservation(ledger):
    client, _ = api(ledger, lambda: httpx.Response(200, text="[7]"))
    assert client.odds("decision").body == b"[7]"   # Las cuotas pagadas se conservan
    assert ledger.spent("2026-12") == 3


def test_only_events_and_odds_are_allowed(ledger):
    client, seen = api(ledger, lambda: reply(200, 10, 0))
    for endpoint in ("scores", "historical", "../scores", "events/x/odds"):
        with pytest.raises(ValueError):
            client._send(endpoint, {})
    assert seen == []


def test_key_never_appears_in_errors_or_logs(ledger, caplog):
    caplog.set_level(logging.DEBUG)

    def fail():
        raise httpx.ConnectError(f"https://example.com/?apiKey={FAKE}")

    for answer in (fail, lambda: httpx.Response(401, text=FAKE), lambda: reply(200, 13, 3)):
        client, _ = api(ledger, answer)
        try:
            client.odds("decision")
        except OddsApiError as e:
            assert FAKE not in "".join(traceback.format_exception(e))
    assert FAKE not in caplog.text
    for a in ledger.attempts():
        assert FAKE not in str(a)
