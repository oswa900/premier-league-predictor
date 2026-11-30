"""Ninguna prueba puede usar internet ni las carpetas reales del proyecto."""

from __future__ import annotations

import socket

import pytest

from plp.paths import Paths

_LOCAL = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def no_internet(monkeypatch: pytest.MonkeyPatch) -> None:
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def connect(self: socket.socket, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in _LOCAL:
            raise AssertionError("Una prueba intentó usar internet")
        return real_connect(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and host not in _LOCAL:
            raise AssertionError("Una prueba intentó usar internet")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture
def paths(tmp_path) -> Paths:
    # La carpeta incluye espacios y acentos, como la del proyecto real.
    home = tmp_path / "Carpeta con acentós y espacios"
    home.mkdir()
    return Paths(home)
