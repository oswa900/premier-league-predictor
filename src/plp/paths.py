"""Rutas del proyecto. PLP_HOME permite usar otra carpeta en las pruebas."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Paths:
    home: Path

    @property
    def config(self) -> Path:
        return self.home / "config"

    @property
    def raw(self) -> Path:
        return self.home / "data" / "raw"

    @property
    def processed(self) -> Path:
        return self.home / "data" / "processed"

    @property
    def operational(self) -> Path:
        """Datos de football-data.org: se guardan aparte para poder borrarlos."""
        return self.home / "data" / "operational"

    @property
    def live(self) -> Path:
        return self.home / "data" / "live"

    @property
    def models(self) -> Path:
        return self.home / "models"

    @property
    def reports(self) -> Path:
        return self.home / "reports"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    @property
    def lock(self) -> Path:
        return self.home / "data" / "update.lock"


def default_paths() -> Paths:
    return Paths(Path(os.environ.get("PLP_HOME", PROJECT)))
