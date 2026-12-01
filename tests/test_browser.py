"""Pruebas de la web en Edge, con el servidor real y datos inventados. Se ejecutan con: pytest -m browser

Primero hay que compilar la web. Las capturas se guardan en reports/private/capturas, que Git ignora. El historial
real nunca se usa.
"""

from __future__ import annotations

import re
import socket
import threading
import time
from datetime import datetime, timedelta

import pytest
import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

from helpers import (
    DECISION, IN_WINDOW, UTC, Clock, FakeOdds, at, context, fixture, prepare, result, season, set_season,
    small_pilot,
)
from plp.api.server import COOLDOWN, DIST, create_app
from plp.api.service import Service
from plp.fsio import read_json
from plp.live import tick as T
from plp.live.forecast import open_ledger
from plp.paths import PROJECT, Paths

pytestmark = pytest.mark.browser

SHOTS = PROJECT / "reports" / "private" / "capturas"
PAGES = {
    "portada": ("partidos", ".match"), "partido": ("partido/brighton-manutd", ".versus h1"),
    "calendario": ("calendario", "tbody tr"), "pronosticos": ("pronosticos", "tbody tr"),
    "tabla": ("tabla", "tbody tr"), "equipos": ("equipos", "tbody tr"), "equipo": ("equipo/arsenal", "dl"),
    "simulador": ("simulador", "#sim-home"), "historial": ("historial", "tbody tr"),
    "rendimiento": ("rendimiento", ".result"), "datos": ("datos", "tbody tr"),
}


class Site:
    """Servidor real en un puerto libre, con un reloj que se puede mover y cuotas inventadas."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.clock = Clock(IN_WINDOW)
        self.odds = FakeOdds(self.clock)
        self.error: Exception | None = None
        self.updating = threading.Event()
        self.updating.set()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def tick(self, when: datetime | None = None, **kwargs) -> dict:
        if when is not None:
            self.clock.now = when
        return T.run_tick(self.paths, context(self.clock, self.odds, lambda p: None), **kwargs)

    def update(self, paths: Paths) -> None:
        """Es la acción del botón Actualizar."""
        assert self.updating.wait(20)
        if self.error:
            raise self.error
        self.tick(force=True)

    def start(self) -> None:
        app = create_app(self.paths, port=self.port, clock=self.clock, update=self.update)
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


@pytest.fixture
def site(tmp_path, monkeypatch):
    if not (DIST / "index.html").exists():
        pytest.fail("Primero compila la web: npm run build en la carpeta web")
    monkeypatch.setattr(T, "rebuild", lambda p, teams: read_json(p.operational / "season.json"))
    small_pilot(monkeypatch, tmp_path)
    s = Site(prepare(Paths(tmp_path / "Datos de prueba con acentós")))
    s.start()
    yield s
    s.updating.set()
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
        c = browser.new_context(
            viewport={"width": width, "height": height}, color_scheme=scheme, locale="es-MX",
            timezone_id="Asia/Tokyo",   # Las horas mostradas no deben depender de la zona de la PC
        )
        contexts.append(c)
        return Tab(c.new_page())

    yield make
    for c in contexts:
        c.close()


def fits(page: Page) -> None:
    over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    # Incluye los textos que sobresalen aunque su caja quepa en la pantalla.
    wide = page.evaluate("""() => {
        const limit = document.documentElement.clientWidth + 1, range = document.createRange();
        return [...document.querySelectorAll('body *')].filter(e => {
            if (e.closest('.days, .top nav, .hidden, thead')) return false;
            range.selectNodeContents(e);
            return Math.max(e.getBoundingClientRect().right, range.getBoundingClientRect().right) > limit;
        }).map(e => `${e.tagName}.${e.className}: ${e.textContent.slice(0, 40)}`);
    }""")
    assert over <= 0, f"La página sobresale {over}px: {wide[-8:]}"


# Navegación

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
    expect(p.get_by_text("Sin apuesta. El modelo no superó la prueba de resultados.")).to_be_visible()
    p.locator(".days a").nth(1).click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Sábado 12 de diciembre")
    p.locator(".match").click()
    expect(p.get_by_role("heading", level=1)).to_contain_text("Everton")
    expect(p.get_by_text("Hay partidos sin resultado hasta el 2026-12-10")).to_be_visible()
    p.get_by_role("link", name="Volver a partidos").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Sábado 12 de diciembre")

    nav = p.get_by_role("navigation", name="Secciones")
    for name, title in (
        ("Calendario", "Calendario 2026-27"), ("Pronósticos", "Pronósticos"), ("Tabla", "Tabla 2026-27"),
        ("Equipos", "Equipos"), ("Simulador", "Simulador"), ("Historial", "Historial"),
        ("Rendimiento", "Rendimiento"), ("Datos", "Datos"),
    ):
        nav.get_by_role("link", name=name, exact=True).click()
        expect(p.get_by_role("heading", level=1)).to_have_text(title)
        expect(nav.locator("[aria-current]")).to_have_text(name)
        expect(p).to_have_title(f"{name} | Víspera")
        expect(p.locator("main")).to_be_focused()
    p.go_back()
    expect(p.get_by_role("heading", level=1)).to_have_text("Rendimiento")
    nav.get_by_role("link", name="Tabla").click()
    p.locator("tbody").get_by_role("link", name="Arsenal").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Arsenal")
    p.get_by_role("link", name="Volver a equipos").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Equipos")
    p.goto(site.url + "#no-existe")
    expect(p.get_by_role("heading", level=1)).to_have_text("Esta página no existe")
    assert t.errors == [] and t.external == []


# Día completo: cuotas, valor simulado, cierre y resultados

def readme_image(p, name):
    """Imagen para el README. La etiqueta evita que los datos parezcan reales si se comparte sin contexto."""
    p.evaluate("""async () => {
        await document.fonts.ready;
        const label = document.createElement("div");
        label.id = "invented";
        label.textContent = "Datos inventados";
        Object.assign(label.style, {position: "fixed", right: "0", bottom: "0", padding: "6px 12px",
            background: "#000", color: "#fff", fontWeight: "700", fontSize: "14px"});
        document.body.append(label);
    }""")
    p.screenshot(path=SHOTS / f"readme-{name}.png")
    p.evaluate("document.getElementById('invented').remove()")


def test_full_day_with_odds_simulated_value_and_results(site, tab):
    t = tab()
    p = t.page
    site.tick()
    assert site.odds.paid == 1
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    readme_image(p, "partidos")
    phone = tab(390, 844, "dark").page
    phone.goto(site.url + "#partido/arsenal-chelsea")
    expect(phone.locator(".range")).to_have_count(3)
    readme_image(phone, "celular")
    p.goto(site.url + "#partido/arsenal-chelsea")
    expect(p.get_by_text("Pronóstico guardado el 4 dic 2026, 11:30. Ya no cambia.")).to_be_visible()
    readme_image(p, "partido")
    expect(p.get_by_text("el mercado sin margen, según 6 casas")).to_be_visible()
    expect(p.locator(".nobet strong")).to_have_text("Sin apuesta")
    row = p.locator("tr", has_text="Arsenal −0.25")
    expect(row).to_contain_text("2.15")
    expect(row).to_contain_text("Pinnacle, 4 dic, 11:30")
    expect(row).to_contain_text("se devuelve")
    expect(p.locator(".chart circle")).to_have_count(1)

    # Diez minutos antes del primer partido se guarda otra captura.
    site.tick(datetime(2026, 12, 5, 12, 20, tzinfo=UTC))
    p.reload()
    expect(p.locator(".chart circle")).to_have_count(2)
    p.get_by_text("Ver las cuotas en una tabla").click()
    expect(p.locator("details tbody tr")).to_have_count(2)
    expect(p.locator("details")).to_contain_text("Antes del cierre")
    p.get_by_label("Opción").select_option(label="Empate")
    expect(p.locator("details tbody tr").first).to_contain_text("3.40")
    p.screenshot(path=SHOTS / "dia-partido-computadora-claro.png", full_page=True)

    p.goto(site.url + "#pronosticos")
    p.get_by_role("button", name="Valor simulado").click()
    expect(p.get_by_text("Ninguna de estas listas es una recomendación.")).to_be_visible()
    expect(p.locator("tbody tr").first).to_contain_text("Sin evidencia")
    labels = set(p.locator("tbody td:nth-child(6) small").all_inner_texts())
    assert labels == {"Cumple", "No cumple"}
    p.screenshot(path=SHOTS / "dia-valor-computadora-claro.png", full_page=True)

    games = season()["fixtures"][:4]
    done = [{**result(g["day"], g["home"], g["away"], 1, 0), "kickoff": g["kickoff"]} for g in games]
    set_season(site.paths, results=[*season()["results"], *done], fixtures=season()["fixtures"][4:])
    site.tick(datetime(2026, 12, 5, 21, 0, tzinfo=UTC))
    p.goto(site.url + "#historial")
    closed = p.locator("tr", has_text="Arsenal - Chelsea")
    expect(closed).to_contain_text("1-0")
    expect(closed).to_contain_text("Cerrado")
    expect(closed).to_contain_text(re.compile("Acertó|Falló"))
    expect(p.get_by_text("0 pronósticos cuentan como evidencia")).to_be_visible()
    # Las referencias de las 15:00 y las 17:30 se perdieron y no se completaron después.
    expect(p.locator("tr", has_text="No se ejecutó durante su horario")).not_to_have_count(0)
    p.locator("#history-status").select_option("closed")
    expect(p.locator("table").first.locator("tbody tr")).to_have_count(4)
    p.screenshot(path=SHOTS / "dia-historial-computadora-claro.png", full_page=True)
    assert t.errors == [] and t.external == []
    saved = [r["data"] for r in open_ledger(site.paths).read() if r["kind"] == "forecast"]
    assert {f["evaluable"] for f in saved} == {False}


def test_missed_forecast_shows_no_probabilities(site, tab):
    site.tick(DECISION + timedelta(minutes=1))
    p = tab().page
    p.goto(site.url + "#partido/arsenal-chelsea")
    expect(p.get_by_text("No se guardó un pronóstico antes del cierre")).to_be_visible()
    expect(p.locator(".range, .scores")).to_have_count(0)
    expect(p.get_by_text("Todavía no se han capturado cuotas de este partido.")).to_be_visible()


def test_numbers_match_the_service(site, tab):
    site.tick()
    service = Service(site.paths, at(site.clock.now))
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    expect(p.locator(".guide dt")).to_have_text(
        ["Datos", "Piloto", "Sin evidencia", "Vista previa", "Guardado", "No se guardó"])
    for i, m in enumerate(service.home()["days"][0]["matches"]):
        row = p.locator(".match").nth(i)
        assert row.locator(".teams span").all_inner_texts() == [m["home"]["name"], m["away"]["name"]]
        shown = [int(x.rstrip("%")) for x in row.locator(".pct span").all_inner_texts()]
        assert shown == pytest.approx([100 * e for e in m["outcomes"]], abs=0.501)
        widths = row.locator(".bar i").evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")
        assert all(abs(w / sum(widths) - e) < 0.01 for w, e in zip(widths, m["outcomes"]))

    detail = service.match("arsenal-chelsea")
    p.goto(site.url + "#partido/arsenal-chelsea")
    expect(p.locator(".range")).to_have_count(3)
    left = p.locator(".track b").evaluate_all("els => els.map(e => parseFloat(e.style.left) / 100)")
    assert left == pytest.approx(detail["prediction"]["outcomes"], abs=1e-4)
    market = p.locator(".track u").evaluate_all("els => els.map(e => parseFloat(e.style.left) / 100)")
    assert market == pytest.approx(detail["market"]["h2h"]["probabilities"], abs=1e-4)
    cells = [float(x) for x in p.locator(".scores td").all_inner_texts()]
    scores = [100 * x for r in detail["prediction"]["scores"] for x in r]
    assert cells == pytest.approx(scores, abs=0.051)
    assert p.locator(".group tbody tr").count() == len(detail["prediction"]["options"])
    o = next(x for x in detail["prediction"]["options"] if x["key"] == "h2h:home")
    cols = p.locator("tr", has_text="Gana Arsenal").locator("td")
    assert cols.nth(2).inner_text() == f"{o['fair_odds']:.2f}"
    # La cuota mínima mostrada nunca puede ser menor que la real.
    assert -1e-9 <= float(cols.nth(3).inner_text()) - o["minimum_odds"] < 0.0101
    assert cols.nth(5).inner_text().startswith(f"{100 * o['value']:+.1f}%".replace("-", "−"))

    p.goto(site.url + "#tabla")
    rows = service.table()["rows"]
    expect(p.locator("tbody tr")).to_have_count(len(rows))
    for i, r in enumerate(rows):
        text = p.locator("tbody tr").nth(i).locator("td").all_inner_texts()
        assert r["team"]["name"] in text[0] and (int(text[1]), int(text[-1])) == (r["played"], r["points"])

    test = service.performance()
    p.goto(site.url + "#rendimiento")
    expect(p.locator(".result strong")).to_have_text("El modelo no superó la prueba")
    for key, name in (("selected", "Poisson (elegido)"), ("elo", "elo-k20"), ("frequency", "Frecuencia")):
        line = p.locator("tbody").first.locator("tr", has_text=name)
        expect(line.locator("td").nth(1)).to_have_text(f"{test['models'][key]['log_loss']:.4f}")
    expect(p.locator(".block").first).to_contain_text("del 16 ago 2024 al 20 sep 2026.")
    expect(p.locator("tr", has_text="Poisson y Elo")).to_contain_text("No es concluyente")
    expect(p.locator("tr", has_text="Elo y frecuencia")).to_contain_text("Elo fue mejor")


# Filtros y simulador

def test_forecast_filters_and_lists(site, tab):
    site.tick()
    p = tab().page
    p.goto(site.url + "#pronosticos")
    rows = p.locator("tbody tr")
    expect(rows).to_have_count(40)
    total = int(p.get_by_role("status").filter(has_text="opci").inner_text().split()[0])
    p.get_by_role("button", name="Mostrar más").click()
    expect(rows).to_have_count(min(80, total))

    def shown() -> list[int]:
        return [int(x.split("%")[0]) for x in p.locator("tbody td:nth-child(3)").all_inner_texts()]

    assert shown() == sorted(shown(), reverse=True)
    p.get_by_label("Mercado").select_option("totals")
    assert set(p.locator("tbody td:first-child small").all_inner_texts()) == {"Más/menos goles"}
    p.get_by_label("Probabilidad mínima").select_option("0.6")
    assert shown() and min(shown()) >= 60
    p.get_by_label("Probabilidad mínima").select_option("0")
    p.get_by_label("Fecha en Londres").select_option("2026-12-12")
    expect(rows.first).to_contain_text("Everton - Arsenal")
    p.get_by_label("Solo con datos completos").check()
    expect(p.get_by_text("Ninguna opción cumple estos filtros.")).to_be_visible()


def test_value_list_explains_when_there_are_no_odds(site, tab):
    p = tab().page
    p.goto(site.url + "#pronosticos")
    p.get_by_role("button", name="Valor simulado").click()
    expect(p.get_by_text("No hay cuotas vigentes guardadas para calcular el valor.")).to_be_visible()


def test_calendar_filters_and_provisional_times(site, tab):
    set_season(site.paths, fixtures=[
        *season()["fixtures"], fixture("2027-01-09", "forest", "arsenal", "SCHEDULED"),
        fixture("2027-01-10", "fulham", "chelsea", "POSTPONED")])
    p = tab().page
    p.goto(site.url + "#calendario")
    expect(p.locator("tbody tr")).to_have_count(7)
    expect(p.locator("tr", has_text="Arsenal - Fulham")).to_contain_text("3-0")
    p.get_by_label("Equipo").select_option(label="Chelsea")
    expect(p.locator("tbody tr")).to_have_count(1)
    p.get_by_label("Mes").select_option("2027-01")
    expect(p.locator("tbody tr")).to_contain_text("Aplazado")
    expect(p.locator("tbody tr")).to_contain_text("Por confirmar")
    p.get_by_label("Equipo").select_option(label="Todos")
    scheduled = p.locator("tr", has_text="Nottingham Forest - Arsenal")
    expect(scheduled).to_contain_text("Horario por confirmar")
    expect(scheduled).not_to_contain_text("15:00")


def test_simulator_and_its_errors(site, tab):
    p = tab().page
    p.goto(site.url + "#simulador")
    p.get_by_label("Local").select_option("arsenal")
    p.get_by_label("Visitante").select_option("arsenal")
    p.get_by_role("button", name="Simular").click()
    expect(p.get_by_role("alert")).to_have_text("Elige dos equipos distintos de esta temporada")
    p.get_by_label("Visitante").select_option("everton")
    expect(p.get_by_role("alert")).to_have_count(0)
    p.get_by_role("button", name="Simular").click()
    expect(p.get_by_role("heading", name="Arsenal - Everton")).to_be_visible()
    expect(p.locator(".range")).to_have_count(3)
    expected = Service(site.paths, at(site.clock.now)).simulate("arsenal", "everton")["prediction"]["outcomes"]
    left = p.locator(".track b").evaluate_all("els => els.map(e => parseFloat(e.style.left) / 100)")
    assert left == pytest.approx(expected, abs=1e-4)
    # La gráfica y la tabla deben redondear igual, aunque los porcentajes sumen 99 o 101.
    def whole(selector):
        return [int(x.split("%")[0]) for x in p.locator(selector).all_inner_texts()]
    assert whole(".range .val") == whole(".group:first-of-type tbody td:nth-child(2)")[:3]
    fits(p)
    p.screenshot(path=SHOTS / "simulacion-computadora-claro.png", full_page=True)
    # Al cambiar un equipo, desaparece el resultado anterior.
    p.get_by_label("Local").select_option("chelsea")
    expect(p.locator("#simulation")).to_have_count(0)
    assert open_ledger(site.paths).read() == []


def test_action_still_works_after_the_server_restarts(site, tab):
    """Al reiniciar Víspera, el token cambia. La página debe pedir uno nuevo."""
    p = tab().page
    p.goto(site.url + "#simulador")
    p.get_by_label("Local").select_option("arsenal")
    p.get_by_label("Visitante").select_option("everton")
    p.get_by_role("button", name="Simular").click()
    expect(p.locator("#simulation")).to_be_visible()
    site.stop()
    site.start()
    p.get_by_label("Visitante").select_option("fulham")
    p.get_by_role("button", name="Simular").click()
    expect(p.get_by_role("heading", name="Arsenal - Fulham")).to_be_visible()


# Botón Actualizar y errores

def test_update_button_shows_progress_refreshes_and_has_a_pause(site, tab):
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".verdict small").first).to_have_text("Vista previa")
    site.updating.clear()
    button = p.locator(".actions button").first
    button.click()
    expect(button).to_have_text("Actualizando…")
    expect(button).to_be_disabled()
    expect(p.locator(".toast")).to_contain_text("Actualizando los datos…")
    site.updating.set()
    expect(p.locator(".toast")).to_contain_text("La actualización terminó.", timeout=20_000)
    # La página se recarga sola: ahora los pronósticos están guardados.
    expect(p.locator(".verdict small").first).to_have_text("Guardado")
    expect(button).to_be_enabled()
    button.click()
    expect(p.locator(".toast")).to_contain_text("Espera unos minutos")
    p.get_by_role("button", name="Cerrar").click()
    expect(p.locator(".toast")).to_have_count(0)
    assert site.odds.paid == 1


def test_update_button_shows_errors_without_details(site, tab):
    p = tab().page
    p.goto(site.url)
    site.error = RuntimeError("detalle privado")
    button = p.locator(".actions button").first
    button.click()
    expect(p.locator(".toast")).to_contain_text("La actualización falló.", timeout=20_000)
    expect(p.locator("body")).not_to_contain_text("privado")
    site.stop()
    site.clock.now += COOLDOWN
    button.click()
    expect(p.locator(".toast")).to_contain_text("No se pudo conectar con Víspera.")
    expect(button).to_be_enabled()


def test_failed_steps_and_missed_captures_are_visible(site, tab):
    pointer = read_json(site.paths.models / "current.json")["active"]
    (site.paths.models / f"{pointer}.json").write_text("{}", encoding="utf-8")
    site.tick(datetime(2026, 12, 5, 20, 0, tzinfo=UTC))
    p = tab().page
    p.goto(site.url + "#datos")
    # El modelo dañado también impide calcular los pronósticos, pero los demás pasos continúan.
    for step, state in (("Modelo", "Error"), ("Pronósticos", "Error"), ("Cuotas", "Correcto")):
        row = p.locator("tr").filter(has=p.get_by_text(step, exact=True))
        expect(row).to_contain_text(state)
    expect(p.get_by_text("No se ejecutó durante su horario").first).to_be_visible()
    p.goto(site.url + "#partidos")
    expect(p.get_by_role("alert")).to_contain_text("No se pudo cargar.")
    p.screenshot(path=SHOTS / "error-computadora-claro.png", full_page=True)


def test_server_failure_and_retry(site, tab):
    p = tab().page
    p.goto(site.url)
    expect(p.locator(".match")).to_have_count(4)
    site.stop()
    p.get_by_role("navigation", name="Secciones").get_by_role("link", name="Historial").click()
    alert = p.get_by_role("alert")
    expect(alert).to_contain_text("No se pudo cargar. No se pudo conectar con Víspera.")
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
    site.tick()
    f = open_ledger(site.paths).file
    f.write_bytes(f.read_bytes().replace(b'"arsenal"', b'"everton"', 1))
    p = tab().page
    p.goto(site.url + "#historial")
    expect(p.get_by_role("alert")).to_contain_text("no es válido")


@pytest.mark.parametrize("route, text", [
    ("partido/arsenal-arsenal", "No hay un partido pendiente"), ("equipo/leeds", "no juega esta temporada"),
])
def test_unknown_items_show_a_clear_error(site, tab, route, text):
    p = tab().page
    p.goto(f"{site.url}#{route}")
    expect(p.get_by_role("alert")).to_contain_text(text)


# Seguridad, tema y accesibilidad

def test_content_from_the_api_is_never_run_as_code(site, tab):
    teams = site.paths.config / "teams.csv"
    attack = "<img src=x onerror=window.hacked=1>"
    teams.write_text(re.sub(r"(?m)^chelsea,Chelsea,", f"chelsea,{attack},", teams.read_text(encoding="utf-8")),
                     encoding="utf-8")
    site.stop()
    site.start()
    p = tab().page
    for route in ("partidos", "partido/arsenal-chelsea", "tabla", "pronosticos"):
        p.goto(f"{site.url}#{route}")
        expect(p.locator("main")).to_contain_text(attack)
        assert p.evaluate("window.hacked") is None and p.locator("main img").count() == 0


def test_other_sites_cannot_read_the_api_or_start_actions(site, tab):
    other = Site(site.paths)      # Otro puerto es otro origen
    other.start()
    try:
        p = tab().page
        p.goto(other.url)
        script = """async ([url, path, options]) => {
            try { await fetch(url + path, options); return 'permitido'; } catch { return 'bloqueado'; }
        }"""
        post = {"method": "POST", "mode": "no-cors", "body": "{}"}
        for path, options in (("api/home", {}), ("api/session", {}), ("api/update", post)):
            assert p.evaluate(script, [site.url, path, options]) == "bloqueado"
        p.goto(site.url)
        assert p.evaluate("fetch('/api/update').then(r => r.json())")["wait_seconds"] == 0
    finally:
        other.stop()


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


CONTRAST = r"""() => {
    const parse = c => { const m = c.match(/[\d.]+/g).map(Number); return m.length < 4 ? [...m, 1] : m; };
    const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3]));
    const lum = c => {
        const [r, g, b] = c.map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
        return .2126 * r + .7152 * g + .0722 * b;
    };
    const back = e => {
        const layers = [];
        for (let x = e; x; x = x.parentElement) {
            const c = parse(getComputedStyle(x).backgroundColor);
            if (c[3] > 0) layers.push(c);
            if (c[3] === 1) break;
        }
        return layers.reverse().reduce((below, c) => over(c, below), [255, 255, 255]);
    };
    const out = new Set(), walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
        const e = walk.currentNode.parentElement, s = getComputedStyle(e);
        if (!walk.currentNode.textContent.trim() || !e.getClientRects().length
            || e.closest('svg, script, noscript, option, .hidden, .skip')) continue;
        const bg = back(e), fg = over(parse(s.color), bg);
        const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x), ratio = (a + .05) / (b + .05);
        const size = parseFloat(s.fontSize), big = size >= 24 || (size >= 18.66 && +s.fontWeight >= 700);
        if (ratio < (big ? 3 : 4.5)) {
            out.add(`${e.tagName}.${e.className} ${ratio.toFixed(2)}: ${e.textContent.slice(0, 30)}`);
        }
    }
    return [...out];
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_text_has_enough_contrast(site, tab, scheme):
    """Contraste WCAG AA: 4.5, o 3 para texto grande. No revisa el texto de las gráficas SVG."""
    site.tick()
    p = tab(scheme=scheme).page
    for route, ready in PAGES.values():
        p.goto(f"{site.url}#{route}")
        expect(p.locator(ready).first).to_be_visible()
        bad = p.evaluate(CONTRAST)
        assert bad == [], f"{route}: {bad[:6]}"


@pytest.mark.parametrize("scheme, theme", [("light", "claro"), ("dark", "oscuro")])
@pytest.mark.parametrize("width, height, size", [
    (1280, 800, "computadora"), (820, 1100, "tableta"), (390, 844, "celular"), (320, 640, "celular-pequeño"),
])
def test_every_page_fits_in_both_themes(site, tab, scheme, theme, width, height, size):
    site.tick()
    site.tick(datetime(2026, 12, 5, 12, 20, tzinfo=UTC))
    site.clock.now = datetime(2026, 12, 5, 12, 25, tzinfo=UTC)
    t = tab(width, height, scheme)
    p = t.page
    for name, (route, ready) in PAGES.items():
        p.goto(f"{site.url}#{route}")
        expect(p.locator(ready).first).to_be_visible()
        p.evaluate("document.fonts.ready")
        assert p.evaluate("[...document.fonts].some(f => f.family === 'Archivo' && f.status === 'loaded')")
        expect(p.locator("html")).to_have_attribute("data-theme", scheme)
        fits(p)
        current = p.locator(".top nav [aria-current]").bounding_box()
        assert 0 <= current["x"] and current["x"] + current["width"] <= width, f"{name}: sección fuera de la vista"
        # Los botones van a la derecha del nombre y arriba del menú, sin encimarse.
        mark, buttons, menu = (p.locator(x).bounding_box() for x in (".mark", ".actions", ".top nav"))
        assert mark["x"] + mark["width"] <= buttons["x"] and buttons["y"] + buttons["height"] <= menu["y"] + 1
        # Ni palabras ni números quedan pegados a la palabra siguiente.
        joined = re.findall(r"\d{4}(?:al|y|de|por) ", p.locator("main").inner_text())
        assert joined == [], f"{name}: {joined}"
        p.screenshot(path=SHOTS / f"{name}-{size}-{theme}.png", full_page=True)
    assert t.errors == [] and t.external == []
