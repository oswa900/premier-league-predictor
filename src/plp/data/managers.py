"""Fechas de nombramiento de técnicos. Se usan solo si la cobertura de cada temporada es suficiente."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from plp.data.rawstore import RawStore
from plp.data.teams import Teams
from plp.sources.download import season_label
from plp.sources.managers import parse_managers

MIN_COVERAGE = 0.95
# Algunos artículos no enlazan el equipo. Ese texto usa su propia lista de nombres exactos.
SOURCES = ("wikipedia", "wikipedia-text")


class ManagerError(RuntimeError):
    """Faltan fechas o equipos."""


@dataclass(frozen=True)
class Appointment:
    team: str
    day: date


def load_appointments(store: RawStore, teams: Teams, first: int, last: int) -> list[Appointment]:
    """Nombramientos de las temporadas `first` a `last`, ambas incluidas."""
    out: set[Appointment] = set()
    for start in range(first, last + 1):
        label = season_label(start)
        entry = store.latest("wikipedia", f"{label}.html")
        if entry is None:
            raise ManagerError(f"Falta el artículo de {label}")
        changes = parse_managers(store.read(entry).decode("utf-8"))
        found = []
        for c in changes:
            ids = {t for s in SOURCES if (t := teams.resolve(s, c.team, date(start, 12, 31)))}
            if c.appointed is not None and len(ids) == 1:
                found.append(Appointment(ids.pop(), c.appointed))
        if not changes or len(found) < MIN_COVERAGE * len(changes):
            raise ManagerError(f"{label}: {len(found)} de {len(changes)} cambios tienen equipo y fecha")
        out.update(found)
    return sorted(out, key=lambda a: (a.day, a.team))
