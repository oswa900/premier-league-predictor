"""Temporada actual: calendario y resultados de football-data.org, comprobados con Wikipedia.

Los datos de football-data.org se guardan en data/operational para poder borrarlos. No se usan para entrenar ni en la
prueba histórica. Un resultado con una sola fuente es provisional.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from plp.data.rawstore import RawEntry, RawStore
from plp.data.reconcile import MAX_GOALS, OF, SIZE, WK
from plp.data.teams import Teams
from plp.fsio import write_json
from plp.paths import Paths
from plp.secrets import Secret
from plp.sources.download import CURRENT_SEASON, download_wikipedia, season_label
from plp.sources.http import Fetcher
from plp.sources.parsers import LONDON, ParseError, RawMatch, parse_openfootball, parse_wikipedia

FDO = "football-data.org"
URL = f"https://api.football-data.org/v4/competitions/PL/matches?season={CURRENT_SEASON}"
ATTRIBUTION = "Football data provided by the Football-Data.org API"

_STATUSES = {"SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "FINISHED", "SUSPENDED", "POSTPONED", "CANCELLED", "AWARDED"}


@dataclass(frozen=True)
class Fixture:
    home: str
    away: str
    kickoff: datetime
    status: str
    score: tuple[int, int] | None

    @property
    def day(self) -> date:
        return self.kickoff.astimezone(LONDON).date()


class SeasonError(RuntimeError):
    """Los datos de la temporada actual no pasaron los controles."""


def refresh(paths: Paths, fetcher: Fetcher, key: Secret) -> None:
    """Descarga ambas fuentes. Ninguna consulta gasta créditos de cuotas."""
    reply = fetcher.get(URL, headers={"X-Auth-Token": key.reveal()})
    RawStore(paths.operational / "raw").save("football-data-org", "pl.json", URL, reply.body)
    # Los originales históricos no cambian: las revisiones de esta temporada se guardan aparte.
    download_wikipedia(fetcher, RawStore(paths.live / "raw"), only_current=True)


def parse_fixtures(body: bytes, teams: Teams) -> list[Fixture]:
    out = []
    unknown: set[str] = set()
    try:
        rows = json.loads(body)["matches"]
        for row in rows:
            kickoff = datetime.strptime(row["utcDate"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            status, score = row["status"], None
            if status not in _STATUSES:
                raise ParseError(f"football-data.org usa un estado desconocido: {status}")
            if status == "FINISHED":
                if row["score"]["duration"] != "REGULAR":
                    raise ParseError("Un partido de liga terminado no indica duración normal")
                full = row["score"]["fullTime"]
                score = (full["home"], full["away"])
                if not all(type(g) is int and 0 <= g <= MAX_GOALS for g in score):
                    raise ParseError("football-data.org tiene un marcador imposible")
            # Se usa el identificador numérico del equipo, que es más estable que el nombre.
            ids = [str(row[side]["id"]) for side in ("homeTeam", "awayTeam")]
            found = [teams.resolve(FDO, i, kickoff.date()) for i in ids]
            unknown |= {i for i, t in zip(ids, found) if t is None}
            if found[0] and found[1]:
                out.append(Fixture(found[0], found[1], kickoff, status, score))
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, ParseError):
            raise
        raise ParseError(f"Formato inesperado de football-data.org: {type(e).__name__}") from None
    if unknown:
        raise SeasonError(f"Equipos sin relacionar en football-data.org: {', '.join(sorted(unknown))}")
    return out


def _scores(source: str, matches: list[RawMatch], teams: Teams) -> dict[tuple[str, str], RawMatch]:
    default = date(CURRENT_SEASON, 12, 31)
    out: dict[tuple[str, str], RawMatch] = {}
    for m in matches:
        home = teams.resolve(source, m.home, m.day or default)
        away = teams.resolve(source, m.away, m.day or default)
        if home is None or away is None:
            raise SeasonError(f"Equipo sin relacionar en {source}: {m.home if home is None else m.away}")
        if (home, away) in out:
            raise SeasonError(f"{source} tiene un partido repetido")
        out[home, away] = m
    return out


def combine(fixtures: list[Fixture], wiki: list[RawMatch], base: list[RawMatch], teams: Teams) -> dict[str, Any]:
    """Confirma cada resultado con dos fuentes. Si alguna contradice, el resultado no se usa."""
    size, expected = SIZE["PL"]
    pairs = Counter((f.home, f.away) for f in fixtures)
    clubs = {t for p in pairs for t in p}
    if len(fixtures) != expected or len(clubs) != size or set(pairs) != {
        (h, a) for h in clubs for a in clubs if h != a
    }:
        raise SeasonError(f"El calendario no está completo: {len(fixtures)} partidos y {len(clubs)} equipos")
    sources = {WK: _scores(WK, wiki, teams), OF: _scores(OF, base, teams)}
    for name, index in sources.items():
        if set(index) != set(pairs):
            raise SeasonError(f"Los partidos de {name} no coinciden con el calendario")

    results: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for f in sorted(fixtures, key=lambda x: (x.kickoff, x.home)):
        info = {"home": f.home, "away": f.away, "day": f.day.isoformat()}
        others = {n: i[f.home, f.away] for n, i in sources.items() if i[f.home, f.away].played}
        if f.status == "AWARDED":
            pending.append({**info, "reason": "resultado administrativo"})
        elif f.score is None:
            if others:
                pending.append({**info, "reason": f"{FDO} todavía no lo da por terminado"})
        elif any((m.home_goals, m.away_goals) != f.score for m in others.values()):
            pending.append({**info, "reason": "marcadores distintos"})
        elif OF in others and others[OF].day != f.day:
            pending.append({**info, "reason": "fechas distintas"})
        elif not others:
            pending.append({**info, "reason": "falta una segunda fuente"})
        else:
            results.append({**info, "kickoff": f.kickoff.isoformat(), "home_goals": f.score[0],
                            "away_goals": f.score[1], "sources": [FDO, *sorted(others)]})
    return {
        "season": season_label(CURRENT_SEASON),
        "attribution": ATTRIBUTION,
        "results": results,
        "pending": pending,
        "fixtures": [
            {"home": f.home, "away": f.away, "kickoff": f.kickoff.isoformat(), "day": f.day.isoformat(),
             "status": f.status}
            for f in sorted(fixtures, key=lambda x: (x.kickoff, x.home)) if f.status != "FINISHED"
        ],
    }


def rebuild(paths: Paths, teams: Teams) -> dict[str, Any]:
    """Cruza los últimos originales. Si algo falla, se conserva el archivo anterior."""
    operational, live, raw = RawStore(paths.operational / "raw"), RawStore(paths.live / "raw"), RawStore(paths.raw)
    label = season_label(CURRENT_SEASON)
    found: dict[str, tuple[RawStore, RawEntry | None]] = {
        FDO: (operational, operational.latest("football-data-org", "pl.json")),
        WK: (live, live.latest("wikipedia", f"{label}.html")),
        OF: (raw, raw.latest("openfootball", f"{label}/1-premierleague.txt")),
    }
    bodies: dict[str, bytes] = {}
    origin: dict[str, Any] = {}
    for name, (store, entry) in found.items():
        if entry is None:
            raise SeasonError(f"Falta descargar {name}")
        bodies[name] = store.read(entry)
        origin[name] = {"fetched_at": entry.fetched_at, "sha256": entry.sha256, "revision": entry.revision}
    data = combine(
        parse_fixtures(bodies[FDO], teams),
        parse_wikipedia(bodies[WK].decode("utf-8")),
        [m for m in parse_openfootball(bodies[OF].decode("utf-8")) if m.regular],
        teams,
    )
    data["origin"] = origin
    write_json(paths.operational / "season.json", data)
    return data
