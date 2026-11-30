"""Escritura segura de archivos y huellas."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value: Any) -> bytes:
    """JSON estable para calcular huellas. Rechaza NaN e infinitos."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8")


def write_atomic(path: Path, data: bytes, *, attempts: int = 15) -> None:
    """Escribe en un archivo temporal de la misma carpeta y lo reemplaza en una sola operación."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Nombre corto: Windows suele limitar la ruta completa a 260 caracteres.
    tmp = path.with_name(f".{uuid.uuid4().hex[:12]}.tmp")
    try:
        with open(tmp, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for i in range(attempts):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                # Windows puede bloquear el archivo un momento (antivirus o lectura en curso).
                if i == attempts - 1:
                    raise
                time.sleep(0.2)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path, value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    write_atomic(path, (text + "\n").encode("utf-8"))


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))
