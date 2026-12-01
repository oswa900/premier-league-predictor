"""Versiones de los datos procesados. Solo se activa una versión que pasa todos los controles.

Los partidos de desarrollo y los de la prueba se guardan en archivos distintos. El código de desarrollo solo usa
`load_dev`, que nunca abre el archivo de la prueba.
"""

from __future__ import annotations

import shutil
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from plp.data.reconcile import Match, Result
from plp.fsio import canonical_json, read_json, sha256, write_json
from plp.paths import Paths

# Fijado en el plan, antes de entrenar. No depende de argumentos ni de configuración.
SEAL_DATE = date(2024, 8, 1)

_COLUMNS = ("league", "season", "day", "home", "away", "home_goals", "away_goals", "score_sources", "date_sources")


class DataError(RuntimeError):
    """Faltan datos válidos o alguien los modificó."""


def fingerprint(matches: Iterable[Match]) -> str:
    return sha256(canonical_json([m.row() for m in matches]))


def _write_db(path: Path, matches: list[Match]) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE matches (league TEXT NOT NULL, season TEXT NOT NULL, day TEXT NOT NULL, home TEXT NOT NULL, "
            "away TEXT NOT NULL, home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL, "
            "score_sources TEXT NOT NULL, date_sources TEXT NOT NULL, PRIMARY KEY (league, season, home, away))"
        )
        db.executemany(
            f"INSERT INTO matches VALUES ({','.join('?' * len(_COLUMNS))})",
            [tuple(m.row()[c] for c in _COLUMNS) for m in matches],
        )


def _read_db(path: Path) -> list[Match]:
    if not path.exists():
        raise DataError(f"Falta {path.name}")
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        rows = db.execute(f"SELECT {','.join(_COLUMNS)} FROM matches ORDER BY day, league, home").fetchall()
    return [
        Match(r[0], r[1], date.fromisoformat(r[2]), r[3], r[4], r[5], r[6],
              tuple(r[7].split("+")), tuple(r[8].split("+")))
        for r in rows
    ]


def publish(paths: Paths, result: Result, raw_hashes: list[str]) -> dict[str, Any]:
    """Guarda una versión y la activa solo si pasó los controles."""
    # Es el mismo orden que usa _read_db. La versión no depende del orden en que llegan los partidos.
    matches = sorted(result.matches, key=lambda m: (m.day, m.league, m.home))
    dev = [m for m in matches if m.day < SEAL_DATE]
    sealed = [m for m in matches if m.day >= SEAL_DATE]
    report: dict[str, Any] = {
        "ok": result.ok,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seal_date": SEAL_DATE.isoformat(),
        "counts": {"dev": len(dev), "sealed": len(sealed)},
        "sha256": {"dev": fingerprint(dev), "sealed": fingerprint(sealed), "raw": sha256(canonical_json(raw_hashes))},
        "problems": result.problems,
        "seasons": result.seasons,
        "reviews": result.reviews,
        # Los conflictos y rechazos pueden incluir marcadores de la prueba, así que el informe solo da el total.
        "totals": {"rejected": len(result.rejected), "conflicts": len(result.conflicts)},
    }
    if not result.ok:
        write_json(paths.processed / "failed.json", report)
        return report
    version = sha256(canonical_json(report["sha256"]))[:16]
    report["version"] = version
    final = paths.processed / "builds" / version
    if not final.exists():
        tmp = paths.processed / "builds" / f".{uuid.uuid4().hex[:8]}"
        tmp.mkdir(parents=True)
        try:
            _write_db(tmp / "dev.sqlite", dev)
            _write_db(tmp / "sealed.sqlite", sealed)
            for name, rows in (("rejected", result.rejected), ("conflicts", result.conflicts)):
                write_json(tmp / f"{name}_dev.json", [r for r in rows if r["day"] < SEAL_DATE.isoformat()])
                write_json(tmp / f"{name}_sealed.json", [r for r in rows if r["day"] >= SEAL_DATE.isoformat()])
            write_json(tmp / "report.json", report)
            if fingerprint(_read_db(tmp / "dev.sqlite")) != report["sha256"]["dev"]:
                raise DataError("Los datos guardados no coinciden con los calculados")
            if fingerprint(_read_db(tmp / "sealed.sqlite")) != report["sha256"]["sealed"]:
                raise DataError("Los datos guardados no coinciden con los calculados")
            tmp.rename(final)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)
    # La versión se activa al final, en una sola operación.
    write_json(paths.processed / "current.json", {"version": version})
    (paths.processed / "failed.json").unlink(missing_ok=True)
    return report


def current(paths: Paths) -> tuple[Path, dict[str, Any]]:
    pointer = read_json(paths.processed / "current.json")
    if pointer is None:
        raise DataError("Todavía no hay datos válidos")
    folder = paths.processed / "builds" / str(pointer["version"])
    report = read_json(folder / "report.json")
    if report is None or not report["ok"]:
        raise DataError("La versión activa de los datos no es válida")
    return folder, report


def load_dev(paths: Paths) -> list[Match]:
    """Partidos de desarrollo. Nunca abre los de la prueba."""
    folder, report = current(paths)
    matches = _read_db(folder / "dev.sqlite")
    if fingerprint(matches) != report["sha256"]["dev"]:
        raise DataError("Los datos de desarrollo cambiaron después de guardarse")
    if any(m.day >= SEAL_DATE for m in matches):
        raise DataError("Los datos de desarrollo incluyen partidos de la prueba")
    return matches


def load_sealed(paths: Paths) -> list[Match]:
    """Partidos de la prueba.

    Solo pueden usarlos la prueba única, que registra su uso antes de leerlos, y el flujo en vivo, que los necesita
    para actualizar la fuerza de los equipos, pero no calcula métricas con ellos.
    """
    folder, report = current(paths)
    matches = _read_db(folder / "sealed.sqlite")
    if fingerprint(matches) != report["sha256"]["sealed"]:
        raise DataError("Los datos de la prueba cambiaron después de guardarse")
    return matches
