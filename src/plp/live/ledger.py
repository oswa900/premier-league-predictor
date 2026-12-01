"""Historial de pronósticos. Solo se agregan registros; nunca se editan ni se borran.

Cada registro incluye la huella del anterior. La cantidad de registros y la última huella se guardan en otro archivo
para detectar también si se borran los últimos. No protege si alguien modifica ambos archivos.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from plp.fsio import canonical_json, read_json, sha256, write_json

GENESIS = "0" * 64


class LedgerError(RuntimeError):
    """El historial fue modificado o está incompleto."""


class Ledger:
    """Para escribir, debe usarse dentro del bloqueo entre procesos."""

    def __init__(self, folder: Path) -> None:
        self.file = folder / "ledger.jsonl"
        self.head = folder / "ledger.head.json"

    def read(self) -> list[dict[str, Any]]:
        """Comprueba todo el historial y devuelve sus registros."""
        records, extra = self._scan()
        if extra:
            # Otro proceso pudo agregar un registro entre ambas lecturas. Se comprueba una vez más.
            records, extra = self._scan()
        # Tras un corte, el último registro puede estar completo sin haberse confirmado. Todavía no cuenta.
        return records[: len(records) - extra]

    def append(self, kind: str, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        if now.tzinfo is None:
            raise ValueError("La hora necesita zona horaria")
        records, extra = self._scan()
        if extra:
            # La cadena es correcta y solo falta confirmar ese registro, así que se conserva.
            self._write_head(records)
        record = {
            "n": len(records) + 1,
            "at": now.astimezone(timezone.utc).isoformat(),
            "kind": kind,
            "data": data,
            "previous": records[-1]["hash"] if records else GENESIS,
        }
        record["hash"] = _hash(record)
        line = canonical_json(record) + b"\n"
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.file, "a+b") as f:
            size = f.seek(0, os.SEEK_END)
            f.seek(0)
            complete = f.read().rfind(b"\n") + 1
            if complete != size:
                # Solo se quita una línea cortada, que nunca llegó a ser un registro.
                f.truncate(complete)
            f.seek(0, os.SEEK_END)
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        self._write_head([*records, record])
        return record

    def _write_head(self, records: list[dict[str, Any]]) -> None:
        write_json(self.head, {"count": len(records), "hash": records[-1]["hash"]})

    def _scan(self) -> tuple[list[dict[str, Any]], int]:
        """Devuelve los registros y cuántos faltan por confirmar: 0 o 1."""
        # Primero se lee la confirmación: así, un registro que se agrega mientras tanto no parece un recorte.
        head = read_json(self.head, {"count": 0, "hash": GENESIS})
        lines = self.file.read_bytes().split(b"\n")[:-1] if self.file.exists() else []
        records: list[dict[str, Any]] = []
        previous = GENESIS
        for i, line in enumerate(lines, 1):
            try:
                record = json.loads(line)
                valid = record["n"] == i and record["previous"] == previous and record["hash"] == _hash(record)
            except (ValueError, KeyError, TypeError):
                valid = False
            if not valid:
                raise LedgerError(f"El registro {i} del historial no es válido")
            previous = record["hash"]
            records.append(record)
        extra = len(records) - head["count"]
        if extra not in (0, 1):
            raise LedgerError("La cantidad de registros del historial no coincide con la confirmada")
        confirmed = records[head["count"] - 1]["hash"] if head["count"] else GENESIS
        if confirmed != head["hash"]:
            raise LedgerError("La última huella del historial no coincide con la confirmada")
        return records, extra


def _hash(record: dict[str, Any]) -> str:
    return sha256(canonical_json({k: v for k, v in record.items() if k != "hash"}))
