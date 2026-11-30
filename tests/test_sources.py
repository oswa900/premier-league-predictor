"""Descargas: permisos, pausas, reintentos y originales. Sin internet."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from plp.data.rawstore import CorruptRaw, RawStore
from plp.sources import download
from plp.sources.http import POLICIES, WIKIPEDIA_UA, Fetcher, FetchError, NotAllowed

ROBOTS = "User-agent: *\nDisallow: /w/\nDisallow: /wiki/Special:\n"


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(handler):
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    t = FakeTime()
    client = httpx.Client(transport=httpx.MockTransport(wrapped), follow_redirects=False)
    return Fetcher(client, sleep=t.sleep, clock=t.clock), seen, t


@pytest.mark.parametrize("url", [
    "https://football-data.co.uk/mmz4281/2526/E0.csv",
    "https://www.football-data.co.uk/data.php",
    "https://fantasy.premierleague.com/api/bootstrap-static/",
    "http://en.wikipedia.org/wiki/X",
    "https://en.wikipedia.org.example.com/wiki/X",
    "https://user" + "@en.wikipedia.org/wiki/X",  # usuario dentro de la URL
    "https://en.wikipedia.org/w/api.php?action=parse",
    "https://en.wikipedia.org/wiki/../w/api.php",
    "https://en.wikipedia.org/wiki/%2e%2e/w/api.php",
    "https://zenodo.org/api/records/23348754",
])
def test_unapproved_requests_never_leave(url):
    fetcher, seen, _ = make(lambda r: httpx.Response(200))
    with pytest.raises(NotAllowed):
        fetcher.get(url)
    assert seen == []


def test_discarded_sources_are_not_in_the_policies():
    assert not any("football-data.co.uk" in h or "premierleague.com" in h for h in POLICIES)


def test_robots_is_checked_before_the_page():
    fetcher, seen, _ = make(lambda r: httpx.Response(200, text=ROBOTS))
    with pytest.raises(NotAllowed):
        fetcher.get("https://en.wikipedia.org/wiki/Special:Export")
    assert [r.url.path for r in seen] == ["/robots.txt"]


def test_unreadable_robots_blocks_the_request():
    fetcher, seen, _ = make(lambda r: httpx.Response(404))
    with pytest.raises(NotAllowed):
        fetcher.get("https://en.wikipedia.org/wiki/X")
    assert len(seen) == 1


def test_project_link_is_only_sent_to_wikipedia():
    fetcher, seen, _ = make(lambda r: httpx.Response(200, text=ROBOTS))
    fetcher.get("https://en.wikipedia.org/wiki/X")
    fetcher.get("https://raw.githubusercontent.com/openfootball/england/x")
    fetcher.get("https://api.football-data.org/v4/competitions/PL")
    agents = {r.url.host: r.headers["user-agent"] for r in seen}
    assert agents.pop("en.wikipedia.org") == WIKIPEDIA_UA
    assert all("oswa900" not in a for a in agents.values())


def test_waits_between_requests_to_the_same_host():
    fetcher, _, t = make(lambda r: httpx.Response(200, text=ROBOTS))
    fetcher.get("https://en.wikipedia.org/wiki/X")  # robots.txt y la página
    fetcher.get("https://en.wikipedia.org/wiki/Y")
    assert t.sleeps == [5.0, 5.0]


def test_longer_robots_delay_is_respected():
    fetcher, _, t = make(lambda r: httpx.Response(200, text="User-agent: *\nCrawl-delay: 20\n"))
    fetcher.get("https://zenodo.org/records/23348754/files/x.csv")
    assert t.sleeps == [20.0]


def test_retries_and_respects_retry_after():
    answers = [httpx.Response(429, headers={"Retry-After": "30"}), httpx.Response(503), httpx.Response(200, text="ok")]
    fetcher, seen, t = make(lambda r: answers.pop(0))
    assert fetcher.get("https://raw.githubusercontent.com/openfootball/x").body == b"ok"
    assert len(seen) == 3
    assert 30.0 in t.sleeps and 10.0 in t.sleeps


def test_does_not_retry_before_the_requested_time():
    fetcher, seen, _ = make(lambda r: httpx.Response(429, headers={"Retry-After": "3600"}))
    with pytest.raises(FetchError, match="esperar"):
        fetcher.get("https://raw.githubusercontent.com/openfootball/x")
    assert len(seen) == 1


@pytest.mark.parametrize("status", [301, 302, 401, 403, 404])
def test_blocks_and_redirects_are_not_followed_or_retried(status):
    fetcher, seen, _ = make(lambda r: httpx.Response(status, headers={"Location": "https://example.com/"}))
    with pytest.raises(FetchError, match=str(status)):
        fetcher.get("https://raw.githubusercontent.com/openfootball/x")
    assert len(seen) == 1


def test_errors_do_not_show_headers():
    def fail(request):
        raise httpx.ConnectError("detalle con CLAVE-FALSA")

    fetcher, seen, _ = make(fail)
    with pytest.raises(FetchError) as e:
        fetcher.get("https://api.football-data.org/v4/x", headers={"X-Auth-Token": "CLAVE-FALSA"})
    assert "CLAVE-FALSA" not in str(e.value)
    assert len(seen) == 4


# Originales

def test_originals_keep_every_version(paths):
    store = RawStore(paths.raw)
    a = store.save("wikipedia", "2000-01.html", "https://example.com/a", b"uno", revision="1")
    b = store.save("wikipedia", "2000-01.html", "https://example.com/a", b"dos", revision="2")
    assert store.read(a) == b"uno" and store.read(b) == b"dos"
    assert store.latest("wikipedia", "2000-01.html") == b
    # Si el contenido se repite, se registra la descarga sin duplicar el archivo.
    c = store.save("wikipedia", "2000-01.html", "https://example.com/a", b"uno")
    assert c.file == a.file and len(store.entries()) == 3


def test_changed_original_is_detected(paths):
    store = RawStore(paths.raw)
    e = store.save("x", "a.txt", "https://example.com/a", b"uno")
    (paths.raw / e.file).write_bytes(b"otro")
    with pytest.raises(CorruptRaw):
        store.read(e)
    with pytest.raises(CorruptRaw):
        store.save("x", "a.txt", "https://example.com/a", b"uno")


def test_incomplete_manifest_line_is_recovered(paths):
    store = RawStore(paths.raw)
    store.save("x", "a.txt", "https://example.com/a", b"uno")
    with open(paths.raw / "manifest.jsonl", "ab") as f:
        f.write(b'{"source": "x", "na')
    assert len(store.entries()) == 1
    store.save("x", "b.txt", "https://example.com/b", b"dos")
    assert [e.name for e in store.entries()] == ["a.txt", "b.txt"]


@pytest.mark.parametrize("name", ["../x", "a/../../x", "/x", "C:/x", "a\\b", ""])
def test_unsafe_names_are_rejected(paths, name):
    with pytest.raises(ValueError):
        RawStore(paths.raw).save("x", name, "https://example.com/a", b"")


def test_url_with_key_and_naive_time_are_rejected(paths):
    store = RawStore(paths.raw)
    with pytest.raises(ValueError, match="clave"):
        store.save("x", "a", "https://example.com/a?apiKey=1", b"")
    with pytest.raises(ValueError, match="zona"):
        store.save("x", "a", "https://example.com/a", b"", fetched_at=datetime(2026, 1, 1))
    e = store.save("x", "a", "https://example.com/a", b"", fetched_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert e.fetched_at == "2026-01-01T00:00:00+00:00"


# Descargas completas

def test_openfootball_uses_one_commit_and_saves_nothing_if_one_file_fails(paths):
    commit = "a" * 40

    def handler(request):
        if request.url.host == "api.github.com":
            return httpx.Response(200, text=json.dumps({"sha": commit}))
        assert f"/{commit}/" in request.url.path
        missing = request.url.path.endswith("2026-27/2-championship.txt")
        return httpx.Response(404 if missing else 200, text="= Liga\n")

    fetcher, _, _ = make(handler)
    store = RawStore(paths.raw)
    with pytest.raises(FetchError):
        download.download_openfootball(fetcher, store)
    assert store.entries() == []


def test_zenodo_file_must_match_the_published_hash(paths):
    fetcher, _, _ = make(lambda r: httpx.Response(200, text="User-agent: *\n"))
    store = RawStore(paths.raw)
    with pytest.raises(FetchError, match="huella"):
        download.download_football_charts(fetcher, store)
    assert store.entries() == []


def test_wikipedia_requires_a_revision(paths):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return httpx.Response(200, text='<script>{"wgRevisionId":12345}</script>')

    fetcher, seen, _ = make(handler)
    store = RawStore(paths.raw)
    download.download_wikipedia(fetcher, store, only_current=True)
    assert store.latest("wikipedia", "2026-27.html").revision == "12345"
    assert all(not r.url.path.startswith("/w/") for r in seen)

    fetcher, _, _ = make(lambda r: httpx.Response(200, text="User-agent: *\n"))
    with pytest.raises(FetchError, match="revisión"):
        download.download_wikipedia(fetcher, store, only_current=True)


def test_season_names():
    assert download.season_label(2009) == "2009-10"
    assert download.season_label(1999) == "1999-00"
    assert download.wikipedia_title(2006) == "2006–07 FA Premier League"
    assert download.wikipedia_title(2007) == "2007–08 Premier League"
