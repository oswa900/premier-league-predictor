"""Lectura y control de las cuotas de The Odds API, y probabilidades del mercado sin margen.

No se usan cuotas en contra (lay), incompletas, antiguas o con un margen imposible. Cada descarte guarda su motivo.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any

from plp.data.teams import Teams
from plp.markets.margin import METHODS, OddsError, booksum
from plp.markets.settlement import halves
from plp.sources.parsers import LONDON

SOURCE = "the-odds-api"
SIDES = {"h2h": ("home", "draw", "away"), "totals": ("over", "under"), "spreads": ("home", "away")}
MAIN_TOTAL = 2.5
# Tolera una pequeña diferencia entre los relojes. Una hora más adelantada no es válida.
CLOCK_SKEW = timedelta(seconds=60)


class CaptureError(ValueError):
    """La respuesta completa no tiene el formato esperado."""


@dataclass(frozen=True)
class Quote:
    book: str
    market: str
    # Total de goles o hándicap del local. En 1X2 es None.
    line: float | None
    # En el orden de SIDES.
    prices: tuple[float, ...]
    updated: datetime


@dataclass
class MatchOdds:
    event: str
    home: str
    away: str
    kickoff: datetime
    quotes: list[Quote] = field(default_factory=list)
    rejected: Counter[str] = field(default_factory=Counter)

    @property
    def day(self) -> str:
        return self.kickoff.astimezone(LONDON).date().isoformat()


@dataclass(frozen=True)
class Consensus:
    """Mediana de las probabilidades sin margen de las casas, ajustada para sumar 1."""

    market: str
    line: float | None
    probabilities: tuple[float, ...]
    books: tuple[str, ...]
    oldest: datetime

    @property
    def settles_without_push(self) -> bool:
        return self.line is None or abs(self.line) % 1 == 0.5


def _time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Falta la hora")
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("La hora no tiene zona")
    return t.astimezone(timezone.utc)


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("No es un número")
    return float(value)


def parse_capture(body: bytes, received: datetime, teams: Teams, rules: dict[str, Any]) -> list[MatchOdds]:
    """`rules` es el apartado "live" del protocolo."""
    if received.tzinfo is None:
        raise ValueError("La hora de captura necesita zona")
    try:
        rows = json.loads(body)
    except ValueError:
        raise CaptureError("La respuesta no es JSON") from None
    if not isinstance(rows, list):
        raise CaptureError("La respuesta no es una lista de partidos")
    out: list[MatchOdds] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        try:
            kickoff = _time(row["commence_time"])
            names = (row["home_team"], row["away_team"])
            event, books = str(row["id"]), row["bookmakers"]
            ids = [teams.resolve(SOURCE, n, kickoff.astimezone(LONDON).date()) for n in names]
        except (KeyError, TypeError, ValueError) as e:
            raise CaptureError(f"Un partido no tiene el formato esperado: {type(e).__name__}") from None
        home, away = ids
        if home is None or away is None:
            # Un equipo nuevo no se adivina. Toda la captura se revisa.
            raise CaptureError(f"Equipo sin relacionar: {names[0] if home is None else names[1]}")
        if home == away or (home, away) in seen:
            raise CaptureError("La captura tiene un partido repetido o no válido")
        seen.add((home, away))
        match = MatchOdds(event, home, away, kickoff)
        _read_books(match, books, names, received, rules)
        out.append(match)
    return sorted(out, key=lambda m: (m.kickoff, m.home))


def _read_books(
    match: MatchOdds, books: Any, names: tuple[str, str], received: datetime, rules: dict[str, Any]
) -> None:
    if not isinstance(books, list):
        raise CaptureError("Las casas no tienen el formato esperado")
    found: dict[tuple[str, str, float | None], list[Quote]] = defaultdict(list)
    for book in books:
        markets = book.get("markets") if isinstance(book, dict) else None
        if not isinstance(markets, list) or not isinstance(book.get("key"), str):
            match.rejected["formato"] += 1
            continue
        for market in markets:
            key = market.get("key") if isinstance(market, dict) else None
            if key not in SIDES:
                # Incluye h2h_lay. Solo se aceptan los nombres exactos.
                match.rejected[f"mercado {key}"] += 1
                continue
            try:
                updated = _time(market.get("last_update"))
                quotes = _quotes(book["key"], key, market["outcomes"], names, updated)
            except (KeyError, TypeError, ValueError):
                match.rejected["incompleta o no válida"] += 1
                continue
            for q in quotes:
                reason = _problem(q, received, rules)
                if reason:
                    match.rejected[reason] += 1
                else:
                    found[q.book, q.market, q.line].append(q)
    for group in found.values():
        if len(group) > 1:
            # No se puede saber cuál es la correcta, así que no se usa ninguna.
            match.rejected["repetida"] += len(group)
        else:
            match.quotes.append(group[0])
    match.quotes.sort(key=lambda q: (q.market, q.line if q.line is not None else 0.0, q.book))


def _quotes(book: str, market: str, outcomes: Any, names: tuple[str, str], updated: datetime) -> list[Quote]:
    home, away = names
    labels = {
        "h2h": {home: "home", "Draw": "draw", away: "away"}, "totals": {"Over": "over", "Under": "under"},
        "spreads": {home: "home", away: "away"},
    }[market]
    lines: dict[float | None, dict[str, float]] = defaultdict(dict)
    for o in outcomes:
        side = labels[o["name"]]
        line = None if market == "h2h" else _number(o["point"])
        if market == "spreads" and side == "away":
            # La línea del visitante es la contraria. "+ 0.0" convierte −0.0 en 0.0.
            line = -line + 0.0 if line is not None else None
        elif line is not None:
            line = line + 0.0
        if line is not None:
            halves(line)
        if side in lines[line]:
            raise ValueError("Opción repetida")
        lines[line][side] = _number(o["price"])
    sides = SIDES[market]
    if not lines or any(set(prices) != set(sides) for prices in lines.values()):
        raise ValueError("Faltan opciones")
    return [Quote(book, market, line, tuple(p[s] for s in sides), updated) for line, p in lines.items()]


def _problem(q: Quote, received: datetime, rules: dict[str, Any]) -> str | None:
    try:
        total = booksum(q.prices)
    except OddsError:
        return "cuota imposible"
    low, high = rules["implied_margin"]
    if not low <= total <= high:
        return "margen imposible"
    if q.updated > received + CLOCK_SKEW:
        return "hora futura"
    if received - q.updated > timedelta(minutes=rules["max_price_age_minutes"]):
        return "cuota antigua"
    return None


def consensus(
    match: MatchOdds, market: str, rules: dict[str, Any], *, method: str | None = None
) -> Consensus | None:
    """Devuelve None si no hay suficientes casas. En goles solo se usa la línea 2.5."""
    remove = METHODS[method or rules["margin_method"]]
    minimum = rules["min_books"][market]
    by_line: dict[float | None, list[Quote]] = defaultdict(list)
    for q in match.quotes:
        if q.market == market and (market != "totals" or q.line == MAIN_TOTAL):
            by_line[q.line].append(q)
    options = []
    for line, quotes in by_line.items():
        fair = []
        used = []
        for q in quotes:
            try:
                fair.append(remove(q.prices))
                used.append(q)
            except OddsError:
                # Shin no admite una suma menor que 1. Esto solo afecta al análisis de sensibilidad.
                continue
        if len(used) < minimum:
            continue
        middle = [median(p[k] for p in fair) for k in range(len(SIDES[market]))]
        total = sum(middle)
        options.append(Consensus(
            market, line, tuple(p / total for p in middle), tuple(q.book for q in used),
            min(q.updated for q in used)))
    if not options:
        return None
    # Más casas, después la más cercana a 50/50 y, si continúa el empate, la menor línea del local.
    return min(options, key=lambda c: (
        -len(c.books), round(abs(c.probabilities[0] - 0.5), 12) if c.market == "spreads" else 0.0,
        c.line if c.line is not None else 0.0))


def implied_by_outcomes(outcomes: tuple[float, ...], line: float) -> float | None:
    """Probabilidad del local, sin contar devoluciones, que implica el 1X2 en las líneas de −0.5 a +0.5.

    En esas líneas, el hándicap depende por completo del 1X2. En las demás devuelve None.
    """
    if abs(line) > 0.5:
        return None
    home, draw, away = outcomes
    parts = halves(line)
    won = lost = 0.0
    for part in parts:
        won += home + (draw if part > 0 else 0.0)
        lost += away + (draw if part < 0 else 0.0)
    return won / (won + lost)

