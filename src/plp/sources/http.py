"""Cliente para consultas SIN costo, limitado a los sitios y rutas aprobados.

The Odds API no pasa por aquí: tiene su propio cliente, porque sus consultas con costo nunca se reintentan.
"""

from __future__ import annotations

import time
import urllib.robotparser
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlsplit

import httpx

from plp import __version__

AGENT = "PremierLeaguePredictorBot"
GENERIC_UA = "generic-data-client/1.0"
# El enlace al proyecto solo se envía a Wikipedia, con permiso del usuario (30/11/2026).
WIKIPEDIA_UA = (
    f"{AGENT}/{__version__} (+https://github.com/oswa900/premier-league-predictor) httpx/{httpx.__version__}"
)
MAX_BYTES = 30_000_000
MAX_WAIT = 120.0


class FetchError(RuntimeError):
    """No se pudo completar la descarga. El mensaje nunca incluye encabezados ni claves."""


class NotAllowed(FetchError):
    """El sitio, la ruta o robots.txt no permiten la consulta."""


@dataclass(frozen=True)
class Policy:
    prefixes: tuple[str, ...]
    min_interval: float
    user_agent: str = GENERIC_UA
    check_robots: bool = False


POLICIES: dict[str, Policy] = {
    "raw.githubusercontent.com": Policy(("/openfootball/",), 0.3),
    "api.github.com": Policy(("/repos/openfootball/",), 1.0),
    # robots.txt excluye /w/ (donde está api.php). Solo se usan artículos normales.
    "en.wikipedia.org": Policy(("/wiki/",), 5.0, WIKIPEDIA_UA, check_robots=True),
    # robots.txt pide esperar 10 segundos y excluye /api, salvo los archivos.
    "zenodo.org": Policy(("/records/23348754/files/",), 10.0, check_robots=True),
    # Plan gratis: 10 consultas por minuto. Con 6.5 segundos hay margen.
    "api.football-data.org": Policy(("/v4/",), 6.5),
}


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    headers: dict[str, str]
    body: bytes


class Fetcher:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        policies: dict[str, Policy] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        attempts: int = 4,
    ) -> None:
        # Las redirecciones se rechazan: podrían llevar a un sitio que no se ha revisado.
        self._client = client or httpx.Client(timeout=45.0, follow_redirects=False)
        self._policies = POLICIES if policies is None else policies
        self._sleep = sleep
        self._clock = clock
        self._attempts = attempts
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, *, headers: dict[str, str] | None = None) -> Response:
        host, policy = self._policy(url)
        if policy.check_robots:
            self._require_robots(url, host, policy)
        response = self._request(url, host, policy, headers or {})
        if response.status != 200:
            raise FetchError(f"{host} respondió {response.status}")
        return response

    def _policy(self, url: str) -> tuple[str, Policy]:
        parts = urlsplit(url)
        host = parts.hostname or ""
        policy = self._policies.get(host)
        if parts.scheme != "https" or policy is None or parts.username or parts.port not in (None, 443):
            raise NotAllowed("Sitio no aprobado")
        # "..", también codificado, podría salir de la ruta aprobada.
        decoded = parts.path.lower().replace("%2e", ".").replace("%2f", "/").replace("%5c", "/")
        if "\\" in parts.path or ".." in decoded.split("/") or not parts.path.startswith(policy.prefixes):
            raise NotAllowed(f"Ruta no aprobada en {host}")
        return host, policy

    def _require_robots(self, url: str, host: str, policy: Policy) -> None:
        parser = self._robots.get(host)
        if parser is None:
            response = self._request(f"https://{host}/robots.txt", host, policy, {})
            if response.status != 200:
                # Sin robots.txt legible no se puede comprobar el permiso.
                raise NotAllowed(f"No se pudo leer robots.txt de {host}")
            parser = urllib.robotparser.RobotFileParser()
            parser.parse(response.body.decode("utf-8", "replace").splitlines())
            self._robots[host] = parser
        agent = policy.user_agent.split("/", 1)[0]
        if not parser.can_fetch(agent, url):
            raise NotAllowed(f"robots.txt de {host} no permite esta ruta")

    def _interval(self, host: str, policy: Policy) -> float:
        parser = self._robots.get(host)
        delay = parser.crawl_delay(policy.user_agent.split("/", 1)[0]) if parser else None
        return max(policy.min_interval, float(delay or 0))

    def _request(self, url: str, host: str, policy: Policy, headers: dict[str, str]) -> Response:
        error = "sin respuesta"
        for attempt in range(self._attempts):
            wait = self._last.get(host, float("-inf")) + self._interval(host, policy) - self._clock()
            if wait > 0:
                self._sleep(wait)
            retry_after = None
            try:
                r = self._client.get(url, headers={**headers, "User-Agent": policy.user_agent})
            except httpx.HTTPError as e:
                error = type(e).__name__
            else:
                if len(r.content) > MAX_BYTES:
                    raise FetchError(f"La respuesta de {host} es demasiado grande")
                if r.status_code != 429 and r.status_code < 500:
                    return Response(url, r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content)
                error = f"HTTP {r.status_code}"
                retry_after = r.headers.get("retry-after")
            finally:
                self._last[host] = self._clock()
            if attempt < self._attempts - 1:
                pause = _retry_seconds(retry_after, attempt)
                if pause > MAX_WAIT:
                    raise FetchError(f"{host} pidió esperar más de {MAX_WAIT:.0f} segundos")
                self._sleep(pause)
        raise FetchError(f"{host} no respondió correctamente: {error}")


def _retry_seconds(value: str | None, attempt: int) -> float:
    base = 5.0 * 2**attempt
    if value is None:
        return base
    try:
        return max(base, float(value))
    except ValueError:
        # Retry-After también puede ser una fecha. En ese caso se espera el máximo permitido.
        return MAX_WAIT
