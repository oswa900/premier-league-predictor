"""Cruce de fuentes históricas y controles de calidad.

Las reglas y los umbrales se fijaron antes de ver cuántos conflictos había. No se relajan para que pasen.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from plp.data.rawstore import RawStore
from plp.data.teams import Teams
from plp.sources.download import CURRENT_SEASON, FIRST_CHAMPIONSHIP, FIRST_SEASON, season_label
from plp.sources.parsers import RawMatch, parse_football_charts, parse_openfootball, parse_wikipedia

OF, WK, FC = "openfootball", "wikipedia", "football-charts"
SIZE = {"PL": (20, 380), "CH": (24, 552)}
FILES = {"PL": "1-premierleague.txt", "CH": "2-championship.txt"}

MIN_SCORE_AGREEMENT = 0.995
MIN_ACCEPTED = 0.99
MIN_DATE_AGREEMENT = 0.99
MAX_GOALS = 15


@dataclass(frozen=True)
class Match:
    league: str
    season: str
    day: date
    home: str
    away: str
    home_goals: int
    away_goals: int
    score_sources: tuple[str, ...]
    date_sources: tuple[str, ...]

    @property
    def id(self) -> str:
        return f"{self.league}:{self.season}:{self.home}:{self.away}"

    def row(self) -> dict[str, Any]:
        return {**asdict(self), "day": self.day.isoformat(), "score_sources": "+".join(self.score_sources),
                "date_sources": "+".join(self.date_sources)}


@dataclass(frozen=True)
class Named:
    """Partido de una fuente con los equipos ya relacionados."""

    home: str
    away: str
    raw: RawMatch

    @property
    def score(self) -> tuple[int, int]:
        assert self.raw.home_goals is not None and self.raw.away_goals is not None
        return self.raw.home_goals, self.raw.away_goals


@dataclass
class Result:
    matches: list[Match] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    seasons: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _resolve(
    source: str, matches: list[RawMatch], teams: Teams, season: str, result: Result
) -> list[Named]:
    # Wikipedia no publica la fecha de cada partido. Para el nombre basta una fecha dentro de la temporada.
    default = date(int(season[:4]), 12, 31)
    out: list[Named] = []
    unknown: set[str] = set()
    for m in matches:
        day = m.day or default
        home, away = teams.resolve(source, m.home, day), teams.resolve(source, m.away, day)
        unknown |= {n for n, t in ((m.home, home), (m.away, away)) if t is None}
        if home and away:
            out.append(Named(home, away, m))
    for name in sorted(unknown):
        result.problems.append(f"{source} {season}: equipo sin relacionar: {name}")
    return out


def _by_pair(matches: list[Named]) -> dict[tuple[str, str], list[Named]]:
    out: dict[tuple[str, str], list[Named]] = defaultdict(list)
    for m in matches:
        out[m.home, m.away].append(m)
    return out


def _check_calendar(league: str, season: str, base: list[Named], result: Result) -> None:
    where = f"{league} {season}"
    size, expected = SIZE[league]
    pairs = Counter((m.home, m.away) for m in base)
    clubs = {t for pair in pairs for t in pair}
    if len(base) != expected or len(clubs) != size:
        result.problems.append(f"{where}: {len(base)} partidos y {len(clubs)} equipos; deben ser {expected} y {size}")
    if any(n > 1 for n in pairs.values()):
        result.problems.append(f"{where}: hay partidos repetidos")
    if any(h == a for h, a in pairs):
        result.problems.append(f"{where}: un equipo juega contra sí mismo")
    if {(h, a) for h in clubs for a in clubs if h != a} != set(pairs):
        result.problems.append(f"{where}: no todas las parejas juegan una vez en cada cancha")
    bad = [m for m in base if m.raw.home_goals is not None and max(m.score) > MAX_GOALS]
    if bad:
        result.problems.append(f"{where}: {len(bad)} marcadores imposibles")
    days: dict[str, list[date]] = defaultdict(list)
    for m in base:
        assert m.raw.day is not None
        # Las fechas de los partidos por jugar pueden ser provisionales: no se usan ni se comprueban.
        if m.raw.home_goals is not None:
            days[m.home].append(m.raw.day)
            days[m.away].append(m.raw.day)
    for team, values in sorted(days.items()):
        values.sort()
        for a, b in zip(values, values[1:]):
            if a == b:
                result.problems.append(f"{where}: {team} tiene dos partidos el {a}")
            elif b - a < timedelta(days=2):
                result.reviews.append({"league": league, "season": season, "team": team,
                                       "days": [a.isoformat(), b.isoformat()], "reason": "menos de 2 días"})


def _reconcile_season(
    league: str, season: str, base: list[Named], second: dict[str, list[Named]], complete: bool, result: Result
) -> None:
    where = f"{league} {season}"
    _check_calendar(league, season, base, result)
    base_pairs = {(m.home, m.away) for m in base}
    indexes = {name: _by_pair(matches) for name, matches in second.items()}
    for name, index in indexes.items():
        if set(index) - base_pairs:
            result.problems.append(f"{where}: {name} tiene parejas que no están en {OF}")

    compared: Counter[str] = Counter()
    agreed: Counter[str] = Counter()
    dates_compared = dates_agreed = accepted = played = awarded = 0

    for m in sorted(base, key=lambda x: (x.raw.day or date.min, x.home)):
        info = {"league": league, "season": season, "day": str(m.raw.day), "home": m.home, "away": m.away}
        if m.raw.status == "awarded":
            played += 1
            awarded += 1
            result.rejected.append({**info, "reason": "resultado administrativo"})
            continue
        if not m.raw.played:
            continue
        played += 1
        assert m.raw.day is not None

        votes: dict[str, tuple[int, int]] = {OF: m.score}
        days: dict[str, date] = {OF: m.raw.day}
        ambiguous = False
        for name, index in indexes.items():
            found = [r for r in index.get((m.home, m.away), []) if r.raw.played]
            if len(found) > 1:
                # Puede ser un playoff o una repetición. Solo se acepta la coincidencia exacta de fecha y marcador.
                exact = [r for r in found if r.raw.day == m.raw.day and r.score == m.score]
                result.conflicts.append({**info, "type": "repetido", "source": name,
                                         "days": sorted(str(r.raw.day) for r in found),
                                         "resolved": len(exact) == 1})
                if len(exact) != 1:
                    compared[name] += 1
                    ambiguous = True
                    continue
                found = exact
            if found:
                votes[name] = found[0].score
                compared[name] += 1
                agreed[name] += found[0].score == m.score
                if found[0].raw.day is not None:
                    days[name] = found[0].raw.day

        if ambiguous:
            # Ni siquiera dos fuentes que coincidan en el marcador demuestran la fecha.
            dates_compared += 1
            result.rejected.append({**info, "reason": "registro repetido sin coincidencia exacta"})
            continue
        if len(days) > 1:
            dates_compared += 1
            if len(set(days.values())) > 1:
                result.conflicts.append({**info, "type": "fecha", "values": {k: str(v) for k, v in days.items()}})
                result.rejected.append({**info, "reason": "fechas distintas sin mayoría"})
                continue
            dates_agreed += 1

        if len(set(votes.values())) > 1:
            result.conflicts.append({**info, "type": "marcador", "values": {k: list(v) for k, v in votes.items()}})
        score, count = Counter(votes.values()).most_common(1)[0]
        single_allowed = league == "CH" and not second
        if count < 2 and not single_allowed:
            reason = "marcadores sin mayoría" if len(votes) > 1 else "falta una segunda fuente"
            result.rejected.append({**info, "reason": reason})
            continue
        accepted += 1
        result.matches.append(Match(
            league, season, m.raw.day, m.home, m.away, *score,
            tuple(k for k, v in votes.items() if v == score), tuple(days),
        ))

    summary: dict[str, Any] = {
        "league": league, "season": season, "complete": complete, "fixtures": len(base), "played": played,
        "accepted": accepted, "second_sources": sorted(second),
        "score_agreement": {n: {"compared": compared[n], "agreed": agreed[n]} for n in sorted(second)},
        "date_agreement": {"compared": dates_compared, "agreed": dates_agreed},
    }
    result.seasons.append(summary)
    if not complete:
        return
    if played != SIZE[league][1]:
        result.problems.append(f"{where}: la temporada terminó, pero hay {played} resultados")
    if league == "PL":
        if compared[WK] != 380:
            result.problems.append(f"{where}: Wikipedia tiene {compared[WK]} de 380 marcadores")
        if accepted < MIN_ACCEPTED * played:
            result.problems.append(f"{where}: se aceptaron {accepted} de {played} partidos")
    for name in second:
        if compared[name] != played - awarded:
            result.problems.append(f"{where}: {name} solo permite comparar {compared[name]} partidos")
        if agreed[name] < MIN_SCORE_AGREEMENT * compared[name]:
            result.problems.append(f"{where}: {name} coincide en {agreed[name]} de {compared[name]} marcadores")
    if dates_compared and dates_agreed < MIN_DATE_AGREEMENT * dates_compared:
        result.problems.append(f"{where}: coinciden {dates_agreed} de {dates_compared} fechas")


def build(store: RawStore, teams: Teams) -> tuple[Result, list[str]]:
    """Devuelve el resultado y las huellas de los originales usados."""
    result = Result()
    used: list[str] = []

    def read(source: str, name: str) -> str:
        entry = store.latest(source, name)
        if entry is None:
            raise FileNotFoundError(f"Falta descargar {source}: {name}")
        used.append(entry.sha256)
        return store.read(entry).decode("utf-8")

    charts = parse_football_charts(read(FC, "matches.csv"))
    commits = set()
    for league, first in (("PL", FIRST_SEASON), ("CH", FIRST_CHAMPIONSHIP)):
        for start in range(first, CURRENT_SEASON + 1):
            season = season_label(start)
            name = f"{season}/{FILES[league]}"
            raw = [m for m in parse_openfootball(read(OF, name)) if m.regular]
            entry = store.latest(OF, name)
            commits.add(entry.revision if entry else None)
            base = _resolve(OF, raw, teams, season, result)
            second: dict[str, list[Named]] = {}
            if league == "PL":
                second[WK] = _resolve(WK, parse_wikipedia(read(WK, f"{season}.html")), teams, season, result)
            if (league, season) in charts:
                second[FC] = _resolve(FC, charts[league, season], teams, season, result)
            _reconcile_season(league, season, base, second, start < CURRENT_SEASON, result)
    if len(commits) != 1:
        result.problems.append("Los archivos de openfootball no son del mismo commit")
    result.matches.sort(key=lambda m: (m.day, m.league, m.home))
    return result, sorted(used)
