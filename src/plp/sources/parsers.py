"""Lectores de las fuentes históricas. Una línea o celda desconocida es un error: nunca se ignora."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")


class ParseError(ValueError):
    """El formato no es el esperado."""


@dataclass(frozen=True)
class RawMatch:
    """Partido como aparece en una fuente. `home` y `away` son nombres sin relacionar."""

    home: str
    away: str
    day: date | None
    home_goals: int | None
    away_goals: int | None
    regular: bool = True
    # Hora tal como aparece en openfootball. Puede mezclar zonas horarias: no se usa como hora de inicio.
    listed_time: str | None = None
    kickoff_utc: str | None = None
    # "awarded": decidido administrativamente. "extra_time": playoff con prórroga. Ninguno sirve para los modelos.
    status: str = "normal"

    @property
    def played(self) -> bool:
        return self.status == "normal" and self.home_goals is not None


# openfootball

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_DAY = rf"({'|'.join(_WEEKDAYS)}) ({'|'.join(_MONTHS)}) (\d{{1,2}})"
_RANGE = re.compile(rf"# Dates?\s+{_DAY} (\d{{4}}) - {_DAY} (\d{{4}})(?: \(\d+d\))?")
_DATE_LINE = re.compile(rf"{_DAY}(?: (\d{{4}}))?")
_REGULAR = re.compile(r"(?:Regular, )?Matchday \d+|Regular Season - \d+")
_TIME = re.compile(r"(\d{1,2})[:.](\d{2})\s+(.+)")
_SCORE = r"(\d{1,2})-(\d{1,2})(?: \((\d{1,2})-(\d{1,2})\))?"
_NAME = r"[^\W\d_](?:[^\d()\[\]]*[^\W\d_.)])?"
_EXTRA = r"(?:\d{1,2}-\d{1,2} pen\. )?\d{1,2}-\d{1,2} a\.e\.t\. \(\d{1,2}-\d{1,2}(?:, \d{1,2}-\d{1,2})?\)"
_EXTRA_LINE = re.compile(rf"({_NAME})\s+v\s+({_NAME})\s+{_EXTRA}|({_NAME})\s+{_EXTRA}\s+({_NAME})")
_VERSUS = re.compile(rf"({_NAME})\s+v\s+({_NAME})(?:\s+{_SCORE})?")
_MIDDLE = re.compile(rf"({_NAME})\s+{_SCORE}\s+({_NAME})")


def _parse_day(groups: tuple[str, ...], year: int) -> date | None:
    weekday, month, day = groups
    try:
        d = date(year, _MONTHS.index(month) + 1, int(day))
    except ValueError:
        return None
    return d if d.weekday() == _WEEKDAYS.index(weekday) else None


def parse_openfootball(text: str) -> list[RawMatch]:
    first: date | None = None
    last: date | None = None
    day: date | None = None
    regular: bool | None = None
    time: str | None = None
    depth = 0
    out: list[RawMatch] = []
    for number, original in enumerate(text.lstrip("﻿").splitlines(), 1):
        line = original.strip()

        def fail(reason: str) -> ParseError:
            return ParseError(f"Línea {number}: {reason}")

        if not line or line.startswith("="):
            continue
        # Goleadores: pueden ocupar varias líneas, hasta cerrar el paréntesis.
        if depth or line.startswith("("):
            depth += line.count("(") - line.count(")")
            if depth < 0:
                raise fail("paréntesis sin abrir")
            continue
        if line.startswith("#"):
            m = _RANGE.fullmatch(line)
            if m:
                g = m.groups()
                first, last = _parse_day(g[0:3], int(g[3])), _parse_day(g[4:7], int(g[7]))
                if first is None or last is None or first > last:
                    raise fail("rango de fechas no válido")
            continue
        if line.startswith("▪"):
            regular = bool(_REGULAR.fullmatch(line[1:].strip()))
            day = time = None
            continue
        m = _DATE_LINE.fullmatch(line)
        if m:
            if first is None or last is None:
                raise fail("falta el rango de fechas de la temporada")
            *parts, year = m.groups()
            years = [int(year)] if year else range(first.year, last.year + 1)
            # El día de la semana y el rango de la temporada determinan el año.
            found = [d for y in years if (d := _parse_day(tuple(parts), y)) and first <= d <= last]
            if len(found) != 1:
                raise fail("fecha imposible o ambigua")
            day, time = found[0], None
            continue
        if day is None or regular is None:
            raise fail("partido sin fecha o sin jornada")
        m = _TIME.fullmatch(line)
        if m:
            if int(m[1]) > 23 or int(m[2]) > 59:
                raise fail("hora imposible")
            time, line = f"{int(m[1]):02d}:{m[2]}", m[3]
        if m := _EXTRA_LINE.fullmatch(line):
            if regular:
                raise fail("prórroga en la fase regular")
            out.append(RawMatch(m[1] or m[3], m[2] or m[4], day, None, None, False, time, status="extra_time"))
            continue
        status = "normal"
        if line.endswith("[awarded]"):
            line, status = line.removesuffix("[awarded]").strip(), "awarded"
        if m := _VERSUS.fullmatch(line):
            home, away, hg, ag, hh, ah = m.groups()
        elif m := _MIDDLE.fullmatch(line):
            home, hg, ag, hh, ah, away = m.groups()
        else:
            raise fail("formato desconocido")
        if hh is not None and (int(hh) > int(hg) or int(ah) > int(ag)):
            raise fail("el descanso tiene más goles que el final")
        out.append(RawMatch(
            home.strip(), away.strip(), day,
            None if hg is None else int(hg), None if ag is None else int(ag),
            regular, time, status=status,
        ))
        if status == "awarded" and hg is None:
            raise fail("resultado administrativo sin marcador")
    if depth:
        raise ParseError("Paréntesis sin cerrar al final del archivo")
    if not out:
        raise ParseError("El archivo no contiene partidos")
    return out


# football-charts (Zenodo)

_FC_LEAGUES = {"premier": "PL", "cha": "CH"}


def parse_football_charts(text: str) -> dict[tuple[str, str], list[RawMatch]]:
    """Devuelve los partidos por (liga, temporada). La fecha se convierte de UTC a Londres."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    needed = {"league", "season", "kickoff_utc", "home_team", "away_team", "ft_result", "home_goals", "away_goals"}
    if not needed <= set(reader.fieldnames or ()):
        raise ParseError("Faltan columnas en football-charts")
    out: dict[tuple[str, str], list[RawMatch]] = {}
    for row in reader:
        league = _FC_LEAGUES.get(row["league"])
        if league is None:
            continue
        where = f"football-charts, línea {reader.line_num}"
        m = re.fullmatch(r"(\d{4})-(\d{4})", row["season"])
        if not m or int(m[2]) != int(m[1]) + 1:
            raise ParseError(f"{where}: temporada no válida")
        try:
            kickoff = datetime.strptime(row["kickoff_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=ZoneInfo("UTC"))
            hg, ag = int(row["home_goals"]), int(row["away_goals"])
        except ValueError as e:
            raise ParseError(f"{where}: fecha o marcador no válido") from e
        if row["ft_result"] != f"{hg}:{ag}":
            raise ParseError(f"{where}: las columnas del marcador no coinciden")
        out.setdefault((league, f"{m[1]}-{m[2][2:]}"), []).append(RawMatch(
            row["home_team"].strip(), row["away_team"].strip(), kickoff.astimezone(LONDON).date(), hg, ag,
            kickoff_utc=row["kickoff_utc"],
        ))
    return out


# Wikipedia

_CELL_SCORE = re.compile(r"(\d{1,2})\s*[–-]\s*(\d{1,2})")
_UNPLAYED = {"", "—", "–", "-", "a"}


class _Grid(HTMLParser):
    """Lee la tabla "Home \\ Away". Guarda el texto de cada celda y el título de su primer enlace."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[tuple[str, str | None]]]] = []
        self._open: list[list[list[tuple[str, str | None]]]] = []
        self._cells: list[dict | None] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "table":
            self._open.append([])
            self._cells.append(None)
        elif not self._open:
            return
        elif tag == "tr":
            self._open[-1].append([])
        elif tag in ("td", "th") and self._open[-1]:
            self._cells[-1] = {"text": "", "title": None}
        elif tag in ("sup", "style", "script"):
            # Notas al pie y estilos: no forman parte del marcador.
            self._skip += 1
        elif tag == "a" and not self._skip and self._cells[-1] and self._cells[-1]["title"] is None:
            self._cells[-1]["title"] = a.get("title")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("sup", "style", "script"):
            self._skip = max(0, self._skip - 1)
        elif not self._open:
            return
        elif tag in ("td", "th") and self._cells[-1] is not None:
            cell = self._cells[-1]
            self._open[-1][-1].append((" ".join(cell["text"].split()), cell["title"]))
            self._cells[-1] = None
        elif tag == "table":
            self.tables.append(self._open.pop())
            self._cells.pop()

    def handle_data(self, data: str) -> None:
        if self._cells and self._cells[-1] is not None and not self._skip:
            self._cells[-1]["text"] += data


def parse_wikipedia(html: str) -> list[RawMatch]:
    """Lee la matriz de resultados. El nombre es el título enlazado del equipo; no incluye fechas."""
    grid = _Grid()
    grid.feed(html)
    found = [t for t in grid.tables if t and t[0] and re.fullmatch(r"Home\s*\\\s*Away", t[0][0][0])]
    if len(found) != 1:
        raise ParseError(f"Se esperaba una matriz de resultados y hay {len(found)}")
    header, *rows = found[0]
    columns = [title for _, title in header[1:]]
    if len(columns) != 20 or any(c is None for c in columns) or len(set(columns)) != 20:
        raise ParseError("Las columnas de la matriz no son 20 equipos distintos")
    rows = [r for r in rows if len(r) > 1]
    if [r[0][1] for r in rows] != columns or any(len(r) != 21 for r in rows):
        raise ParseError("Las filas y las columnas de la matriz no coinciden")
    out = []
    for i, row in enumerate(rows):
        for j, (text, _) in enumerate(row[1:]):
            score = _CELL_SCORE.fullmatch(text)
            if i == j:
                if score:
                    raise ParseError("La diagonal de la matriz contiene un marcador")
                continue
            if score is None and text.lower() not in _UNPLAYED:
                raise ParseError(f"Celda desconocida en la matriz: fila {i + 1}, columna {j + 1}")
            out.append(RawMatch(
                columns[i], columns[j], None,
                int(score[1]) if score else None, int(score[2]) if score else None,
            ))
    return out


def decision_cutoff(match_day: date) -> date:
    """Último día con resultados utilizables para un partido jugado el día D (fecha de Londres): D−2."""
    return match_day - timedelta(days=2)
