"""Control de créditos de The Odds API. La cuenta se comparte con Liga MX.

Cada intento con costo se guarda ANTES de enviarse. Si no se sabe cuánto costó, cuenta la reserva completa.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

PLAN = 500
PROJECT_LIMIT = 200
# 10 menos que el límite total de 450: Liga MX puede gastar con un dato de consumo atrasado.
ACCOUNT_LIMIT = 440
TEST_LIMIT = 10
PURPOSES = ("decision", "reference", "test")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, reserved_at TEXT NOT NULL, purpose TEXT NOT NULL,
    reserved INTEGER NOT NULL, actual INTEGER, finished_at TEXT, outcome TEXT
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, month TEXT NOT NULL, seen_at TEXT NOT NULL,
    used INTEGER NOT NULL, remaining INTEGER NOT NULL
);
"""


class CreditsBlocked(RuntimeError):
    """No se permite gastar. El mensaje explica el motivo."""


@dataclass(frozen=True)
class Usage:
    """Consumo oficial de la cuenta, según los encabezados de una respuesta."""

    used: int
    remaining: int
    last: int | None
    seen_at: datetime


def month_of(when: datetime) -> str:
    if when.tzinfo is None:
        raise ValueError("La fecha necesita zona horaria")
    return when.astimezone(timezone.utc).strftime("%Y-%m")


def parse_usage(headers: dict[str, str], seen_at: datetime) -> Usage | None:
    """Devuelve None si falta un encabezado o no es un entero: en ese caso no se puede gastar."""

    def number(name: str) -> int | None:
        value = headers.get(name, "").strip()
        return int(value) if value.isascii() and value.isdigit() else None

    used, remaining = number("x-requests-used"), number("x-requests-remaining")
    if used is None or remaining is None:
        return None
    return Usage(used, remaining, number("x-requests-last"), seen_at)


def read_summary(path: Path, month: str) -> dict[str, Any]:
    """Consumo para mostrarlo en la web. No crea ni modifica el registro."""
    out: dict[str, Any] = {"month": month, "spent": 0, "by_purpose": {p: 0 for p in PURPOSES}, "account": None}
    if not path.exists():
        return out
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        for purpose, cost in db.execute(
                "SELECT purpose, SUM(COALESCE(actual, reserved)) FROM attempts WHERE month = ? GROUP BY purpose",
                (month,)):
            out["by_purpose"][purpose] = cost
        row = db.execute("SELECT used, remaining, seen_at FROM observations ORDER BY id DESC LIMIT 1").fetchone()
    out["spent"] = sum(out["by_purpose"].values())
    if row:
        out["account"] = {"used": row[0], "remaining": row[1], "seen_at": row[2]}
    return out


class CreditLedger:
    """Debe usarse dentro del bloqueo entre procesos."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        # Un corte de energía no debe borrar una reserva ya confirmada.
        db.execute("PRAGMA synchronous=FULL")
        return db

    def spent(self, month: str, purpose: str | None = None) -> int:
        """Costo real o, si no se conoce, la reserva completa."""
        sql = "SELECT COALESCE(SUM(COALESCE(actual, reserved)), 0) FROM attempts WHERE month = ?"
        args: list[str] = [month]
        if purpose is not None:
            sql, args = sql + " AND purpose = ?", [month, purpose]
        with closing(self._connect()) as db:
            return int(db.execute(sql, args).fetchone()[0])

    def observe(self, usage: Usage) -> None:
        """Guarda el consumo oficial. Rechaza una bajada que no se pueda explicar."""
        month = month_of(usage.seen_at)
        with closing(self._connect()) as db, db:
            previous = db.execute("SELECT month, used FROM observations ORDER BY id DESC LIMIT 1").fetchone()
            if previous and month < previous[0]:
                raise CreditsBlocked("El reloj de la PC retrocedió a un mes anterior")
            if previous and previous[0] == month and usage.used < previous[1]:
                # No se guarda: así, el bloqueo continúa hasta que se revise o cambie el mes.
                raise CreditsBlocked("El consumo oficial bajó durante el mes y no se puede comprobar el reinicio")
            db.execute(
                "INSERT INTO observations (month, seen_at, used, remaining) VALUES (?, ?, ?, ?)",
                (month, usage.seen_at.isoformat(), usage.used, usage.remaining),
            )

    def reserve(self, cost: int, purpose: str, official: Usage | None, now: datetime) -> int:
        """Comprueba todos los límites y guarda la reserva. Devuelve su número."""
        if purpose not in PURPOSES or cost <= 0:
            raise ValueError("Uso o costo no válido")
        if official is None:
            raise CreditsBlocked("La API no indicó el consumo de la cuenta")
        age = (now - official.seen_at).total_seconds()
        if not 0 <= age <= 60:
            raise CreditsBlocked("El consumo oficial debe consultarse justo antes de gastar")
        month = month_of(now)
        if month != month_of(official.seen_at):
            raise CreditsBlocked("El mes cambió durante la consulta")
        self.observe(official)
        if official.used + official.remaining != PLAN:
            raise CreditsBlocked(f"La cuenta no muestra un plan de {PLAN} créditos")
        if self._unexpected_cost():
            raise CreditsBlocked("Una consulta anterior costó más de lo previsto; hay que revisarla")
        spent = self.spent(month)
        if self._confirmed(month) > official.used:
            raise CreditsBlocked("El consumo oficial es menor que el registrado por este proyecto")
        if spent + cost > PROJECT_LIMIT:
            raise CreditsBlocked(f"Se alcanzó el límite de {PROJECT_LIMIT} créditos al mes de este proyecto")
        if official.used + cost > ACCOUNT_LIMIT or official.remaining < cost:
            raise CreditsBlocked(f"Se alcanzó el límite de {ACCOUNT_LIMIT} créditos de la cuenta")
        if purpose == "test" and self.spent(month, "test") + cost > TEST_LIMIT:
            raise CreditsBlocked(f"Se alcanzó el límite de {TEST_LIMIT} créditos para pruebas")
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "INSERT INTO attempts (month, reserved_at, purpose, reserved) VALUES (?, ?, ?, ?)",
                (month, now.isoformat(), purpose, cost),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def finish(self, attempt: int, outcome: str, usage: Usage | None, now: datetime) -> None:
        """Guarda el resultado. Solo se cambia la reserva si la API indicó el costo real."""
        with closing(self._connect()) as db, db:
            changed = db.execute(
                "UPDATE attempts SET outcome = ?, finished_at = ?, actual = ? WHERE id = ? AND outcome IS NULL",
                (outcome, now.isoformat(), usage.last if usage else None, attempt),
            ).rowcount
        if changed != 1:
            raise ValueError("La reserva no existe o ya estaba cerrada")
        if usage is not None:
            self.observe(usage)

    def attempts(self) -> Iterator[dict[str, object]]:
        with closing(self._connect()) as db:
            db.row_factory = sqlite3.Row
            yield from [dict(r) for r in db.execute("SELECT * FROM attempts ORDER BY id")]

    def _confirmed(self, month: str) -> int:
        """Solo costos confirmados: un intento sin respuesta pudo no cobrarse."""
        with closing(self._connect()) as db:
            row = db.execute("SELECT COALESCE(SUM(actual), 0) FROM attempts WHERE month = ?", (month,)).fetchone()
        return int(row[0])

    def _unexpected_cost(self) -> bool:
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM attempts WHERE actual > reserved LIMIT 1").fetchone() is not None
