"""Descarga de las fuentes históricas aprobadas."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Callable
from urllib.parse import quote

from plp.data.rawstore import RawStore
from plp.sources.http import Fetcher, FetchError

FIRST_SEASON = 2000
CURRENT_SEASON = 2026
FIRST_CHAMPIONSHIP = 2004

ZENODO_URL = "https://zenodo.org/records/23348754/files/football_charts_matches.csv?download=1"
ZENODO_MD5 = "0b0a72c2c316e6b7a3f522d2e3fb258f"  # Publicado en la ficha de Zenodo

_REVISION = re.compile(rb'"wgRevisionId"\s*:\s*(\d+)')
_COMMIT = re.compile(r"[0-9a-f]{40}")


def season_label(start: int) -> str:
    return f"{start}-{(start + 1) % 100:02d}"


def wikipedia_title(start: int) -> str:
    league = "FA Premier League" if start < 2007 else "Premier League"
    return f"{start}–{(start + 1) % 100:02d} {league}"


def wikipedia_url(start: int) -> str:
    return "https://en.wikipedia.org/wiki/" + quote(wikipedia_title(start).replace(" ", "_"))


def download_openfootball(fetcher: Fetcher, store: RawStore) -> str:
    """Todos los archivos salen del mismo commit, para no mezclar versiones."""
    api = fetcher.get("https://api.github.com/repos/openfootball/england/commits/master")
    commit = str(json.loads(api.body).get("sha", ""))
    if not _COMMIT.fullmatch(commit):
        raise FetchError("GitHub no devolvió un commit válido")
    base = f"https://raw.githubusercontent.com/openfootball/england/{commit}"
    files: list[tuple[str, str, bytes]] = []
    for start in range(FIRST_SEASON, CURRENT_SEASON + 1):
        label = season_label(start)
        leagues = ["1-premierleague"] + (["2-championship"] if start >= FIRST_CHAMPIONSHIP else [])
        for league in leagues:
            url = f"{base}/{label}/{league}.txt"
            body = fetcher.get(url).body
            if not body.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"="):
                raise FetchError(f"Formato inesperado en openfootball: {label}/{league}")
            files.append((f"{label}/{league}.txt", url, body))
    # Se guarda al final: si una descarga falla, no queda un commit a medias.
    for name, url, body in files:
        store.save("openfootball", name, url, body, revision=commit)
    return f"{len(files)} archivos del commit {commit[:8]}"


def download_wikipedia(fetcher: Fetcher, store: RawStore, *, only_current: bool = False) -> str:
    starts = [CURRENT_SEASON] if only_current else range(FIRST_SEASON, CURRENT_SEASON + 1)
    count = 0
    for start in starts:
        url = wikipedia_url(start)
        body = fetcher.get(url).body
        revision = _REVISION.search(body)
        if revision is None:
            raise FetchError(f"El artículo {season_label(start)} no indica su revisión")
        store.save("wikipedia", f"{season_label(start)}.html", url, body, revision=revision.group(1).decode())
        count += 1
    return f"{count} artículos"


def download_football_charts(fetcher: Fetcher, store: RawStore) -> str:
    body = fetcher.get(ZENODO_URL).body
    # MD5 solo sirve aquí para comprobar el archivo con la huella publicada. Internamente se usa SHA-256.
    if hashlib.md5(body, usedforsecurity=False).hexdigest() != ZENODO_MD5:
        raise FetchError("El archivo de Zenodo no coincide con la huella publicada")
    store.save("football-charts", "matches.csv", ZENODO_URL, body, revision="zenodo-23348754")
    return f"{len(body):,} bytes"


SOURCES: dict[str, Callable[[Fetcher, RawStore], str]] = {
    "openfootball": download_openfootball,
    "football-charts": download_football_charts,
    "wikipedia": download_wikipedia,
}
