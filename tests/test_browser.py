"""Pruebas de la web en Edge, con el servidor real y datos inventados. Se ejecutan con: pytest -m browser

Primero hay que compilar la web. Las capturas se guardan en reports/private/capturas, que Git ignora.
"""

from __future__ import annotations

import re
import shutil
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

from plp.api.server import DIST, create_app
from plp.api.service import Service
from plp.data.builds import publish
from plp.data.reconcile import Result
from plp.fsio import write_json
from plp.live.forecast import update_history
from plp.paths import PROJECT, Paths
from test_flow import DECISION, at, fixture, played, season

pytestmark = pytest.mark.browser

SHOTS = PROJECT / "reports" / "private" / "capturas"
CLUBS = ("arsenal", "chelsea", "everton", "fulham", "brighton", "manutd", "newcastle", "forest")
# A las 17:30 de Londres: el primer día todavía se puede guardar.
NOW = DECISION - timedelta(minutes=30)


class Site:
    """Servidor real en un puerto libre. El reloj se puede cambiar durante la prueba."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.now = NOW
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def clock(self) -> datetime:
        return self.now

    def start(self) -> None:
        app = create_app(self.paths, port=self.port, clock=self.clock)
        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        end = time.monotonic() + 10
        while not self._server.started:
            assert time.monotonic() < end, "El servidor no inició"
            time.sleep(0.05)

    def stop(self) -> None:
        if self._server and self._thread:
            self._server.should_exit = True
            self._thread.join(10)
            assert not self._thread.is_alive()
            self._server = None


def sample_season() -> dict:
    day = "2026-12-05"
    games = [
        ("12:30", "arsenal", "chelsea"), ("15:00", "brighton", "manutd"), ("15:00", "everton", "fulham"),
        ("17:30", "newcastle", "forest"),
    ]
    fixtures = [{**fixture(day, h, a), "kickoff": f"{day}T{t}:00+00:00"} for t, h, a in games]
    fixtures.append({**fixture("2026-12-06", "fulham", "brighton", "SCHEDULED"),
                     "kickoff": "2026-12-06T14:00:00+00:00"})
    return season(fixtures=fixtures)


@pytest.fixture
def site(tmp_path):
    if not (DIST / "index.html").exists():
        pytest.fail("Primero compila la web: npm run build en la carpeta web")
    paths = Paths(tmp_path / "Datos de prueba con acentós")
    shutil.copytree(PROJECT / "config", paths.config, ignore=shutil.ignore_patterns("local.properties"))
    start = datetime(2023, 9, 2, tzinfo=timezone.utc).date()
    pairs = [(h, a) for h in CLUBS for a in CLUBS if h != a]
    publish(paths, Result(matches=[
        played(start + timedelta(days=4 * i), h, a, (i * 7) % 4, (i * 5) % 3) for i, (h, a) in enumerate(pairs)
    ]), ["x"])
    write_json(paths.operational / "season.json", sample_season())
    s = Site(paths)
    s.start()
    yield s
    s.stop()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        yield b
        b.close()


class Tab:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.errors: list[str] = []
        self.external: list[str] = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type in ("error", "warning") else None)
        page.on("request", lambda r: None if r.url.startswith(("http://127.0.0.1:", "data:"))
                else self.external.append(r.url))


@pytest.fixture
def tab(browser):
    contexts = []

    def make(width: int = 1280, height: int = 800, scheme: str = "light") -> Tab:
        context = browser.new_context(
            viewport={"width": width, "height": height}, color_scheme=scheme, locale="es-MX",
            timezone_id="Asia/Tokyo",   # Las horas mostradas no deben depender de la zona de la PC
        )
        contexts.append(context)
        return Tab(context.new_page())

    yield make
    for c in contexts:
        c.close()


def fits(page: Page) -> None:
    over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    # Incluye los textos que sobresalen aunque su caja quepa en la pantalla.
    wide = page.evaluate("""() => {
        const limit = document.documentElement.clientWidth + 1, range = document.createRange();
        return [...document.querySelectorAll('body *')].filter(e => {
            range.selectNodeContents(e);
            return Math.max(e.getBoundingClientRect().right, range.getBoundingClientRect().right) > limit;
        }).map(e => `${e.tagName}.${e.className} ${getComputedStyle(e).overflowX}: ${e.textContent.slice(0, 40)}`);
    }""")
    assert over <= 0, f"La página sobresale {over}px: {wide[-8:]}"


def test_click_through_the_whole_site(site, tab):
    t = tab()
    p = t.page
    p.goto(site.url)
    expect(p.get_by_role("heading", level=1)).to_have_text("Sábado 5 de diciembre")
    # 18:00 de Londres son las 12:00 en el centro de México.
    expect(p.locator(".cutoff .time")).to_have_text("12:00")
    expect(p.locator(".cutoff .zone b")).to_have_text("18:00")
    expect(p.locator(".cutoff .what")).to_contain_text("4 partidos del sábado 5 de diciembre")
    assert p.locator(".slot .when b").all_inner_texts() == ["06:30", "09:00", "11:30"]
    assert p.locator(".slot .when span").all_inner_texts() == [
        "12:30 en Londres", "15:00 en Londres", "17:30 en Londres"]
    expect(p.locator(".match")).to_have_count(4)
    expect(p.get_by_text("Sin apuesta.")).to_be_visible()

    p.locator(".days a").nth(1).click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Domingo 6 de diciembre")
    expect(p.locator(".match")).to_have_count(1)
    p.locator(".match").click()
    expect(p.get_by_role("heading", level=1)).to_contain_text("Fulham")
    expect(p.get_by_text("El horario no está confirmado")).to_be_visible()
    p.get_by_role("link", name="Volver a partidos").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Domingo 6 de diciembre")

    p.get_by_role("link", name="Historial").click()
    expect(p.get_by_text("Todavía no hay registros.")).to_be_visible()
    p.get_by_role("link", name="Datos", exact=True).click()
    expect(p.get_by_role("heading", name="Temporada 2026-27")).to_be_visible()
    p.go_back()
    expect(p.get_by_role("heading", level=1)).to_have_text("Historial")
    p.goto(site.url + "#no-existe")
    expect(p.get_by_role("heading", level=1)).to_have_text("Esta página no existe")
    assert t.errors == [] and t.external == []


def test_numbers_match_the_service(site, tab):
    service = Service(site.paths, at(site.now))
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    for i, m in enumerate(service.home()["days"][0]["matches"]):
        row = p.locator(".match").nth(i)
        assert row.locator(".teams span").all_inner_texts() == [m["home"]["name"], m["away"]["name"]]
        shown = [int(x.rstrip("%")) for x in row.locator(".pct span").all_inner_texts()]
        assert sum(shown) == 100
        # El redondeo para sumar 100 puede mover un porcentaje menos de 1 punto.
        assert all(abs(s - 100 * e) < 1 for s, e in zip(shown, m["prediction"]["elo"]))
        # Las barras deben tener la proporción real.
        widths = row.locator(".bar i").evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")
        assert all(abs(w / sum(widths) - e) < 0.01 for w, e in zip(widths, m["prediction"]["elo"]))
    detail = service.match("arsenal-chelsea")
    p.goto(site.url + "#partido/arsenal-chelsea")
    expect(p.locator(".range")).to_have_count(3)
    left = p.locator(".track b").evaluate_all("els => els.map(e => parseFloat(e.style.left) / 100)")
    assert left == pytest.approx(detail["prediction"]["elo"], abs=1e-4)


def test_saved_missed_and_closed_forecasts(site, tab):
    t = tab()
    p = t.page
    update_history(site.paths, site.clock)
    p.goto(site.url + "#partido/arsenal-chelsea")
    expect(p.get_by_text("Pronóstico guardado el 4 dic 2026, 11:30. Ya no cambia.")).to_be_visible()
    # El domingo no se guardó a tiempo.
    site.now = DECISION + timedelta(days=1, minutes=1)
    update_history(site.paths, site.clock)
    p.goto(site.url + "#partido/fulham-brighton")
    p.reload()
    expect(p.get_by_text("No se guardó un pronóstico antes del cierre")).to_be_visible()
    expect(p.locator(".range")).to_have_count(0)

    data = sample_season()
    data["results"].append({**fixture("2026-12-05", "arsenal", "chelsea"), "home_goals": 2, "away_goals": 1,
                            "sources": ["football-data.org", "wikipedia"]})
    data["fixtures"] = data["fixtures"][1:]
    write_json(site.paths.operational / "season.json", data)
    site.now = DECISION + timedelta(days=3)
    update_history(site.paths, site.clock)
    p.goto(site.url + "#historial")
    row = p.locator("tbody tr", has_text="Arsenal - Chelsea")
    expect(row).to_contain_text("2-1")
    expect(row).to_contain_text("Cerrado")
    expect(p.locator("tbody tr", has_text="Fulham - Brighton")).to_contain_text("Perdido")
    p.screenshot(path=SHOTS / "historial-computadora-claro.png", full_page=True)
    assert t.errors == []


def test_theme_follows_the_system_and_remembers_the_choice(site, tab):
    p = tab(scheme="dark").page
    p.goto(site.url)
    root = p.locator("html")
    expect(root).to_have_attribute("data-theme", "dark")
    p.get_by_role("button", name="Modo claro").click()
    expect(root).to_have_attribute("data-theme", "light")
    p.reload()
    expect(root).to_have_attribute("data-theme", "light")
    expect(p.get_by_role("button", name="Modo oscuro")).to_be_visible()


def test_server_failure_keeps_data_and_retry_works(site, tab):
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    site.stop()
    p.get_by_role("link", name="Historial").click()
    alert = p.get_by_role("alert")
    expect(alert).to_contain_text("No se pudo cargar. No se pudo conectar con Víspera.")
    p.screenshot(path=SHOTS / "error-computadora-claro.png", full_page=True)
    site.start()
    p.get_by_role("button", name="Reintentar").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Historial")
    expect(alert).to_have_count(0)


def test_failed_refresh_keeps_the_previous_data(site, tab):
    p = tab().page
    p.clock.install()
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    site.stop()
    p.clock.run_for(61_000)
    expect(p.get_by_role("alert")).to_contain_text("No se pudo actualizar.")
    expect(p.locator(".match")).to_have_count(4)
    site.start()
    p.clock.run_for(61_000)
    expect(p.get_by_role("alert")).to_have_count(0)


def test_damaged_history_shows_a_clear_error(site, tab):
    update_history(site.paths, site.clock)
    f = site.paths.live / "history" / "ledger.jsonl"
    f.write_bytes(f.read_bytes().replace(b'"arsenal"', b'"everton"', 1))
    p = tab().page
    p.goto(site.url + "#historial")
    expect(p.get_by_role("alert")).to_contain_text("no es válido")


def test_unknown_match_shows_a_clear_error(site, tab):
    p = tab().page
    p.goto(site.url + "#partido/arsenal-arsenal")
    expect(p.get_by_role("alert")).to_contain_text("No hay un partido pendiente con esos equipos")


def test_content_from_the_api_is_never_run_as_code(site, tab):
    teams = site.paths.config / "teams.csv"
    attack = "<img src=x onerror=window.hacked=1>"
    teams.write_text(re.sub(r"(?m)^chelsea,Chelsea,", f"chelsea,{attack},", teams.read_text(encoding="utf-8")),
                     encoding="utf-8")
    site.stop()
    site.start()
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match").first).to_contain_text(attack)
    assert p.evaluate("window.hacked") is None and p.locator(".match img").count() == 0


def test_other_sites_cannot_read_the_api(site, tab):
    other = Site(site.paths)      # Otro puerto es otro origen
    other.start()
    try:
        p = tab().page
        p.goto(other.url)
        blocked = p.evaluate("url => fetch(url + 'api/home').then(() => false, () => true)", site.url)
        assert blocked
    finally:
        other.stop()


def test_keyboard_navigation(site, tab):
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    p.keyboard.press("Tab")
    expect(p.get_by_role("link", name="Ir al contenido")).to_be_focused()
    p.keyboard.press("Enter")
    expect(p.locator("main")).to_be_focused()
    p.locator(".match").first.focus()
    p.keyboard.press("Enter")
    expect(p.get_by_role("heading", level=1)).to_contain_text("Arsenal")
    expect(p.locator("main")).to_be_focused()


@pytest.mark.parametrize("scheme, theme", [("light", "claro"), ("dark", "oscuro")])
@pytest.mark.parametrize("width, height, size", [
    (1280, 800, "computadora"), (820, 1100, "tableta"), (390, 844, "celular"), (320, 640, "celular-pequeño"),
])
def test_every_page_fits_in_both_themes(site, tab, scheme, theme, width, height, size):
    update_history(site.paths, at(DECISION + timedelta(days=1)))
    t = tab(width, height, scheme)
    p = t.page
    for name, route, ready in (
        ("portada", "partidos", ".match"), ("partido", "partido/brighton-manutd", ".versus h1"),
        ("historial", "historial", "tbody tr"), ("datos", "datos", "tbody tr"),
    ):
        p.goto(f"{site.url}#{route}")
        expect(p.locator(ready).first).to_be_visible()
        p.evaluate("document.fonts.ready")
        assert p.evaluate("[...document.fonts].some(f => f.family === 'Archivo' && f.status === 'loaded')")
        expect(p.locator("html")).to_have_attribute("data-theme", scheme)
        fits(p)
        p.screenshot(path=SHOTS / f"{name}-{size}-{theme}.png", full_page=True)
    assert t.errors == [] and t.external == []
