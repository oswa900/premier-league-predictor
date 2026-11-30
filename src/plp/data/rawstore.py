"""Archivos originales. Cada versión se guarda una sola vez y nunca se sobrescribe."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from plp.fsio import canonical_json, sha256, write_atomic

_NAME = re.compile(r"[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*")
_SECRET_PARAMS = {"apikey", "api_key", "key", "token"}


class CorruptRaw(RuntimeError):
    """Un original cambió o desapareció después de guardarse."""


@dataclass(frozen=True)
class RawEntry:
    source: str
    name: str
    url: str
    fetched_at: str
    sha256: str
    size: int
    revision: str | None
    file: str


class RawStore:
    """Guarda el contenido por su huella y registra cada descarga en manifest.jsonl."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._manifest = root / "manifest.jsonl"

    def save(
        self, source: str, name: str, url: str, body: bytes, *, revision: str | None = None,
        fetched_at: datetime | None = None,
    ) -> RawEntry:
        if not _NAME.fullmatch(source) or not _NAME.fullmatch(name) or ".." in name:
            raise ValueError("Nombre de original no válido")
        if any(k.lower() in _SECRET_PARAMS for k, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)):
            raise ValueError("La URL contiene una clave")
        when = fetched_at or datetime.now(timezone.utc)
        if when.tzinfo is None:
            raise ValueError("La fecha de descarga necesita zona horaria")
        digest = sha256(body)
        # El nombre legible queda en el manifiesto. Así, la ruta es corta en Windows.
        relative = f"objects/{digest[:2]}/{digest}"
        path = self._root / relative
        if path.exists():
            if sha256(path.read_bytes()) != digest:
                raise CorruptRaw(f"El original {relative} cambió")
        else:
            write_atomic(path, body)
        entry = RawEntry(
            source, name, url, when.astimezone(timezone.utc).isoformat(timespec="seconds"),
            digest, len(body), revision, relative,
        )
        self._append(entry)
        return entry

    def entries(self) -> list[RawEntry]:
        if not self._manifest.exists():
            return []
        lines = self._manifest.read_bytes().split(b"\n")
        # Si la última línea quedó a medias por un corte, todavía no cuenta como registro.
        return [RawEntry(**json.loads(line)) for line in lines[:-1] if line]

    def latest(self, source: str, name: str) -> RawEntry | None:
        found = [e for e in self.entries() if e.source == source and e.name == name]
        return found[-1] if found else None

    def read(self, entry: RawEntry) -> bytes:
        path = self._root / entry.file
        if not path.exists():
            raise CorruptRaw(f"Falta el original {entry.file}")
        body = path.read_bytes()
        if sha256(body) != entry.sha256:
            raise CorruptRaw(f"El original {entry.file} cambió")
        return body

    def _append(self, entry: RawEntry) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        with open(self._manifest, "a+b") as f:
            size = f.seek(0, os.SEEK_END)
            if size:
                f.seek(0)
                complete = f.read().rfind(b"\n") + 1
                if complete != size:
                    # Quita únicamente la línea incompleta que dejó un corte.
                    f.truncate(complete)
            f.seek(0, os.SEEK_END)
            f.write(canonical_json(asdict(entry)) + b"\n")
            f.flush()
            os.fsync(f.fileno())
