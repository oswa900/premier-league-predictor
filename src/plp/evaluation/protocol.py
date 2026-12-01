"""Protocolo fijado antes de entrenar. No se usa si el archivo, la guía o sus huellas cambiaron."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from plp.fsio import sha256
from plp.paths import PROJECT

VERSION = 2
FILES = ("config/protocol.json", "docs/protocolo.md")
LOCK = "config/protocol.lock.json"


class ProtocolError(RuntimeError):
    """El protocolo cambió o no es válido."""


@dataclass(frozen=True)
class Protocol:
    raw: dict[str, Any]
    sha256: str

    def __getitem__(self, key: str) -> Any:
        return self.raw[key]

    @property
    def seed(self) -> int:
        return int(self.raw["seed"])

    @property
    def configurations(self) -> list[dict[str, Any]]:
        return list(self.raw["configurations"])

    def family(self, name: str) -> list[dict[str, Any]]:
        return [c for c in self.configurations if c["family"] == name]

    @property
    def pandemic(self) -> tuple[date, date]:
        first, last = self.raw["data"]["pandemic"]
        return date.fromisoformat(first), date.fromisoformat(last)


def fingerprints(root: Path = PROJECT) -> dict[str, str]:
    """Los saltos de línea se normalizan: Git puede cambiarlos en Windows sin cambiar el contenido."""
    return {name: sha256((root / name).read_bytes().replace(b"\r\n", b"\n")) for name in FILES}


def validate(raw: dict[str, Any]) -> None:
    configurations = raw["configurations"]
    ids = [c["id"] for c in configurations]
    if len(set(ids)) != len(ids):
        raise ProtocolError("Hay configuraciones repetidas")
    if len(ids) > raw["selection"]["max_configurations"]:
        raise ProtocolError("Hay demasiadas configuraciones")
    selectable, reference = raw["selection"]["family_order"], raw["selection"]["reference_only"]
    if set(selectable) & set(reference) or {c["family"] for c in configurations} != {*selectable, *reference}:
        raise ProtocolError("Las familias no coinciden con las configuraciones")
    groups = raw["features"]["groups"]
    for c in configurations:
        if not set(c.get("groups", [])) <= set(groups) or not set(c.get("members", [])) <= set(ids):
            raise ProtocolError(f"La configuración {c['id']} usa un grupo o modelo que no existe")


def load(root: Path = PROJECT) -> Protocol:
    path = root / LOCK
    if not path.exists():
        raise ProtocolError("El protocolo todavía no está fijado")
    current = fingerprints(root)
    if json.loads(path.read_text(encoding="utf-8")) != {"version": VERSION, "sha256": current}:
        raise ProtocolError("El protocolo cambió después de fijarse. Hace falta una versión nueva")
    raw = json.loads((root / FILES[0]).read_text(encoding="utf-8"))
    if raw["version"] != VERSION:
        raise ProtocolError("La versión del protocolo no es la esperada")
    validate(raw)
    return Protocol(raw, current[FILES[0]])
