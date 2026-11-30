"""Relaciona los nombres de cada fuente con un equipo. Solo acepta nombres exactos, nunca parecidos."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path


class TeamError(ValueError):
    """La configuración de equipos no es válida."""


@dataclass(frozen=True)
class Team:
    id: str
    name: str
    abbr: str


@dataclass(frozen=True)
class _Alias:
    team: str
    start: date
    end: date


class Teams:
    def __init__(self, teams: list[Team], aliases: list[tuple[str, str, str, date | None, date | None]]) -> None:
        self.by_id = {t.id: t for t in teams}
        if len(self.by_id) != len(teams) or len({t.abbr for t in teams}) != len(teams):
            raise TeamError("Hay equipos o abreviaturas repetidos")
        self._aliases: dict[tuple[str, str], list[_Alias]] = {}
        for source, name, team, start, end in aliases:
            if team not in self.by_id:
                raise TeamError(f"El nombre {name!r} apunta a un equipo que no existe")
            new = _Alias(team, start or date.min, end or date.max)
            if new.start > new.end:
                raise TeamError(f"Fechas al revés en {name!r}")
            previous = self._aliases.setdefault((source, name), [])
            if any(a.start <= new.end and new.start <= a.end for a in previous):
                raise TeamError(f"El nombre {name!r} de {source} se repite en las mismas fechas")
            previous.append(new)

    @classmethod
    def load(cls, config: Path) -> "Teams":
        def rows(name: str) -> list[dict[str, str]]:
            with open(config / name, encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))

        def day(value: str) -> date | None:
            return date.fromisoformat(value) if value else None

        return cls(
            [Team(r["id"], r["name"], r["abbr"]) for r in rows("teams.csv")],
            [(r["source"], r["alias"], r["team"], day(r["from"]), day(r["to"])) for r in rows("team_aliases.csv")],
        )

    def resolve(self, source: str, name: str, day: date) -> str | None:
        for a in self._aliases.get((source, name), ()):
            if a.start <= day <= a.end:
                return a.team
        return None
