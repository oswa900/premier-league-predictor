"""Cliente de The Odds API. Solo permite /events (gratis) y /odds (con costo y un único intento)."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import httpx

from plp.live.credits import CreditLedger, Usage, parse_usage
from plp.secrets import Secret
from plp.sources.http import GENERIC_UA

# httpx puede registrar URLs completas, y la clave va en la URL.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).disabled = True

BASE = "https://api.the-odds-api.com/v4/sports/soccer_epl"
MARKETS = ("h2h", "totals", "spreads")
REGIONS = ("eu",)
ODDS_PARAMS = {
    "regions": ",".join(REGIONS), "markets": ",".join(MARKETS), "oddsFormat": "decimal", "dateFormat": "iso",
}
ODDS_COST = len(MARKETS) * len(REGIONS)


class OddsApiError(RuntimeError):
    """La consulta falló. El mensaje no incluye la URL, la clave ni el contenido de la respuesta."""


@dataclass(frozen=True)
class Reply:
    body: bytes
    usage: Usage | None
    requested_at: datetime
    received_at: datetime

    @property
    def public_url(self) -> str:
        return f"{BASE}/odds?" + "&".join(f"{k}={v}" for k, v in ODDS_PARAMS.items())


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class OddsApi:
    def __init__(
        self, key: Secret, ledger: CreditLedger, client: httpx.Client | None = None, *,
        now: Callable[[], datetime] = _utc_now, sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = key
        self._ledger = ledger
        self._client = client or httpx.Client(timeout=30.0, follow_redirects=False)
        self._now = now
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def events(self) -> Reply:
        """Consulta sin costo. Se puede reintentar."""
        for attempt in range(3):
            try:
                return self._send("events", {"dateFormat": "iso"})
            except _Retry as e:
                if attempt == 2:
                    raise OddsApiError(str(e)) from None
                self._sleep(5.0 * 2**attempt)
        raise AssertionError("inalcanzable")

    def odds(self, purpose: str) -> Reply:
        """Consulta con costo. Comprueba el consumo, guarda la reserva y hace UN solo intento."""
        official = self.events().usage
        attempt = self._ledger.reserve(ODDS_COST, purpose, official, self._now())
        try:
            reply = self._send("odds", ODDS_PARAMS)
        except _Retry as e:
            # Pudo haberse cobrado: no se reintenta. Si la respuesta indicó el costo, se usa ese dato.
            self._ledger.finish(attempt, "error", e.usage, self._now())
            raise OddsApiError(str(e)) from None
        except OddsApiError as e:
            self._ledger.finish(attempt, "error", getattr(e, "usage", None), self._now())
            raise
        # Si la respuesta no indica su costo, se conserva la reserva completa. Las cuotas ya pagadas no se pierden.
        self._ledger.finish(attempt, "ok", reply.usage, self._now())
        return reply

    def _send(self, endpoint: str, params: dict[str, str]) -> Reply:
        if endpoint not in ("events", "odds"):
            raise ValueError("Consulta no permitida")
        requested = self._now()
        try:
            r = self._client.get(
                f"{BASE}/{endpoint}", params={**params, "apiKey": self._key.reveal()},
                headers={"User-Agent": GENERIC_UA},
            )
        except httpx.HTTPError as e:
            # "from None": el error original contiene la solicitud y su URL.
            raise _Retry(f"The Odds API no respondió: {type(e).__name__}", None) from None
        received = self._now()
        usage = parse_usage({k.lower(): v for k, v in r.headers.items()}, received)
        if r.status_code == 429 or r.status_code >= 500:
            raise _Retry(f"The Odds API respondió {r.status_code}", usage)
        if r.status_code != 200:
            error = OddsApiError(f"The Odds API respondió {r.status_code}")
            error.usage = usage  # type: ignore[attr-defined]
            raise error
        return Reply(r.content, usage, requested, received)


class _Retry(Exception):
    """Fallo temporal. Solo se reintenta en las consultas sin costo."""

    def __init__(self, message: str, usage: Usage | None) -> None:
        super().__init__(message)
        self.usage = usage
