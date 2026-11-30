"""Claves locales. Nunca se imprimen ni se incluyen en registros o mensajes de error."""

from __future__ import annotations

from pathlib import Path

from plp.paths import PROJECT, Paths

LIGA_MX_PROPERTIES = PROJECT.parent / "liga-mx-predictor" / "config" / "local.properties"


class MissingSecret(RuntimeError):
    """Falta una clave. El mensaje solo indica su nombre y dónde debe estar."""


class Secret:
    """Evita que una clave aparezca por accidente al imprimir o registrar el objeto."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def redact(self, text: str) -> str:
        return text.replace(self._value, "[clave oculta]")

    def __repr__(self) -> str:
        return "Secret([clave oculta])"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("Una clave no se puede serializar")


def read_property(path: Path, name: str) -> Secret | None:
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == name and value.strip():
            return Secret(value.strip())
    return None


def odds_api_key(path: Path = LIGA_MX_PROPERTIES) -> Secret:
    secret = read_property(path, "THE_ODDS_API_KEY")
    if secret is None:
        raise MissingSecret("Falta THE_ODDS_API_KEY en la configuración local de liga-mx-predictor")
    return secret


def football_data_org_key(paths: Paths) -> Secret:
    secret = read_property(paths.config / "local.properties", "FOOTBALL_DATA_ORG_KEY")
    if secret is None:
        raise MissingSecret("Falta FOOTBALL_DATA_ORG_KEY en config/local.properties")
    return secret
