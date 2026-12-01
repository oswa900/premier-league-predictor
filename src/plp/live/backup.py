"""Copia de seguridad de data/live, que no se puede descargar otra vez.

Cada copia usa una carpeta nueva, así que nunca reemplaza otra. Solo recibe su nombre final después de comprobarla.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from plp.data.rawstore import RawStore
from plp.fsio import sha256
from plp.live.ledger import Ledger
from plp.paths import Paths

CREDITS = "credits.sqlite"


class BackupError(RuntimeError):
    """No se pudo crear o comprobar la copia."""


@dataclass(frozen=True)
class Backup:
    folder: Path
    files: int
    records: int


def create_backup(paths: Paths, destination: Path, now: datetime) -> Backup:
    """Debe usarse dentro del bloqueo entre procesos: así, nada cambia durante la copia."""
    source, target = paths.live.resolve(), destination.resolve()
    if not source.is_dir():
        raise BackupError("Todavía no hay datos para respaldar")
    if target.is_relative_to(paths.home.resolve()):
        raise BackupError("Elige una carpeta que esté fuera del proyecto")
    if any((p / ".git").exists() for p in (target, *target.parents)):
        # La copia incluye datos que no se pueden redistribuir.
        raise BackupError("Elige una carpeta que no esté dentro de un repositorio de Git")
    # Si los datos ya están dañados, la copia no serviría.
    records = _check(source)
    final = target / f"vispera-{now.astimezone(timezone.utc):%Y%m%d-%H%M%S}"
    partial = final.with_name(final.name + ".partial")
    try:
        target.mkdir(parents=True, exist_ok=True)
        if final.exists():
            raise BackupError("Ya existe una copia con esa fecha y hora. Inténtalo otra vez")
        partial.mkdir()
    except OSError as e:
        raise BackupError(f"No se pudo usar esa carpeta: {e.strerror}") from None
    try:
        files = _copy(source, partial)
        if _check(partial) != records:
            raise BackupError("El historial copiado no coincide con el original")
        partial.rename(final)
    except (OSError, sqlite3.Error) as e:
        reason = getattr(e, "strerror", None) or type(e).__name__
        raise BackupError(f"No se pudo completar la copia: {reason}") from None
    finally:
        # Si algo falló, solo se borra la carpeta incompleta que se creó aquí.
        if partial.exists():
            shutil.rmtree(partial, ignore_errors=True)
    return Backup(final, files, len(records))


def _check(folder: Path) -> list[str]:
    """Comprueba los originales y el historial. Devuelve la huella de cada registro."""
    store = RawStore(folder / "raw")
    for entry in store.entries():
        store.read(entry)
    return [r["hash"] for r in Ledger(folder / "history").read()]


def _copy(source: Path, target: Path) -> int:
    count = 0
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        # SQLite incluye los cambios de sus archivos auxiliares al copiar la base.
        if file.name.startswith(f"{CREDITS}-"):
            continue
        copy = target / file.relative_to(source)
        copy.parent.mkdir(parents=True, exist_ok=True)
        if file == source / CREDITS:
            _copy_database(file, copy)
        else:
            body = file.read_bytes()
            with open(copy, "xb") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            if sha256(copy.read_bytes()) != sha256(body):
                raise BackupError("Un archivo copiado no coincide con el original")
        count += 1
    return count


def _copy_database(source: Path, target: Path) -> None:
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(target)) as copy:
        db.backup(copy)
        healthy = copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        if not healthy or list(db.iterdump()) != list(copy.iterdump()):
            raise BackupError("El registro de créditos copiado no coincide con el original")
