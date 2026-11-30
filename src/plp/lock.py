"""Bloqueo entre procesos. Windows lo libera si el proceso termina, incluso por un error."""

from __future__ import annotations

import msvcrt
import os
from pathlib import Path
from types import TracebackType


class Busy(RuntimeError):
    """Otro proceso está escribiendo."""


class ProcessLock:
    """Todos los comandos que escriben deben usar este bloqueo."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None

    def __enter__(self) -> "ProcessLock":
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT)
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as e:
            os.close(fd)
            raise Busy("Hay otra actualización en curso") from e
        self._fd = fd
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._fd is None:
            return
        try:
            os.lseek(self._fd, 0, os.SEEK_SET)
            msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(self._fd)
            self._fd = None
