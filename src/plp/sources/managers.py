"""Cambios de técnico en los artículos de temporada de Wikipedia. Este lector no usa marcadores.

Una fecha solo se acepta si tiene día, mes y año. Nunca se completa ni se deduce.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser

from plp.sources.parsers import ParseError

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_DATE = re.compile(rf"(\d{{1,2}}) ({'|'.join(_MONTHS)}) (\d{{4}})")
_SKIP = ("sup", "style", "script")


@dataclass(frozen=True)
class Change:
    """Fila de la tabla. `team` es el título enlazado del equipo o, si no hay enlace, el texto de la celda."""

    team: str
    incoming: str
    appointed: date | None


@dataclass
class _Cell:
    text: str = ""
    title: str | None = None
    rows: int = 1
    columns: int = 1


class _Table(HTMLParser):
    """Lee la primera tabla después del título "Managerial changes"."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_Cell]] = []
        self._found = self._done = False
        self._depth = self._skip = 0
        self._cell: _Cell | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if a.get("id") == "Managerial_changes":
            self._found = True
        if not self._found or self._done:
            return
        if tag == "table":
            self._depth += 1
        elif self._depth != 1:
            return
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th") and self.rows:
            self._cell = _Cell(rows=_span(a.get("rowspan")), columns=_span(a.get("colspan")))
            self.rows[-1].append(self._cell)
        elif tag in _SKIP:
            self._skip += 1
        elif tag == "br" and self._cell:
            self._cell.text += " "
        elif tag == "a" and self._cell and not self._skip and self._cell.title is None:
            self._cell.title = a.get("title")

    def handle_endtag(self, tag: str) -> None:
        if not self._depth or self._done:
            return
        if tag == "table":
            self._depth -= 1
            self._done = self._depth == 0
        elif self._depth != 1:
            return
        elif tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th"):
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell and self._depth == 1 and not self._skip and not self._done:
            self._cell.text += data


def _span(value: str | None) -> int:
    if value is None:
        return 1
    if not value.strip().isdigit() or not 1 <= int(value) <= 100:
        raise ParseError("Una celda combinada no es válida")
    return int(value)


def _expand(rows: list[list[_Cell]]) -> list[list[_Cell]]:
    """Copia cada celda combinada en todas las filas y columnas que ocupa."""
    pending: dict[tuple[int, int], _Cell] = {}
    out = []
    for y, row in enumerate(rows):
        line: list[_Cell] = []
        cells = iter(row)
        while True:
            x = len(line)
            if (y, x) in pending:
                line.append(pending.pop((y, x)))
                continue
            cell = next(cells, None)
            if cell is None:
                break
            for dx in range(cell.columns):
                for dy in range(1, cell.rows):
                    pending[y + dy, x + dx] = cell
                line.append(cell)
        out.append(line)
    if pending:
        raise ParseError("Una celda combinada sobresale de la tabla de técnicos")
    return out


def _clean(text: str) -> str:
    return " ".join(text.split())


def parse_managers(html: str) -> list[Change]:
    table = _Table()
    table.feed(html)
    if not table.rows:
        raise ParseError("No se encontró la tabla de cambios de técnico")
    header, *rows = _expand(table.rows)
    names = [_clean(c.text).lower().replace(" ", "") for c in header]
    try:
        team, incoming, appointed = (names.index(n) for n in ("team", "incomingmanager", "dateofappointment"))
    except ValueError:
        raise ParseError("Faltan columnas en la tabla de técnicos") from None
    out = []
    for row in rows:
        if not row:
            continue
        if len(row) != len(header):
            raise ParseError("Una fila de la tabla de técnicos no tiene todas sus columnas")
        found = _DATE.findall(_clean(row[appointed].text))
        day = None
        # Si hay varias fechas, no se puede saber cuál corresponde.
        if len(found) == 1:
            d, month, year = found[0]
            try:
                day = date(int(year), _MONTHS.index(month) + 1, int(d))
            except ValueError:
                day = None
        out.append(Change(row[team].title or _clean(row[team].text), _clean(row[incoming].text), day))
    return out
