"""Revisión automática. Hace solo lo que corresponde a la hora actual y se recupera si falla un paso.

Cada paso es independiente: si falla uno, los demás continúan. El estado se guarda para mostrarlo en la web.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from plp.data.builds import DataError
from plp.data.rawstore import CorruptRaw, RawStore
from plp.data.teams import TeamError, Teams
from plp.evaluation import protocol as protocol_module
from plp.evaluation.protocol import Protocol, ProtocolError
from plp.fsio import read_json, write_json
from plp.live import production
from plp.live.captures import Api, Capturer, targets
from plp.live.credits import CreditLedger, CreditsBlocked
from plp.live.forecast import (
    NOT_PLAYED, WINDOW, Forecaster, ForecastError, decision_time, model_cutoff, open_ledger, save_forecasts,
    settle_history,
)
from plp.live.ledger import LedgerError
from plp.live.oddsapi import OddsApi, OddsApiError
from plp.live.season import SeasonError, rebuild, refresh
from plp.models.goals import FitError
from plp.paths import Paths
from plp.secrets import MissingSecret, football_data_org_key, odds_api_key
from plp.sources.http import Fetcher, FetchError
from plp.sources.parsers import ParseError

log = logging.getLogger("plp.tick")

# Los mensajes de estos errores son propios y no incluyen claves, URLs ni rutas.
EXPECTED = (
    CorruptRaw, CreditsBlocked, DataError, FetchError, FitError, ForecastError, LedgerError, MissingSecret,
    OddsApiError, ParseError, ProtocolError, SeasonError, TeamError, production.ModelError,
)

DAILY = timedelta(hours=12)
AFTER_MATCH = timedelta(minutes=150)
RESULT_EVERY = timedelta(hours=1)
BEFORE_WINDOW = timedelta(minutes=45)
FRESH = timedelta(hours=2)
RETRY = timedelta(minutes=30)
RETRY_NEAR = timedelta(minutes=10)


@dataclass(frozen=True)
class Context:
    """Todo lo que depende del exterior. Las pruebas lo reemplazan."""

    clock: Callable[[], datetime]
    refresh: Callable[[Paths], None]
    api: Callable[[CreditLedger], Api]


def _refresh(paths: Paths) -> None:
    fetcher = Fetcher()
    try:
        refresh(paths, fetcher, football_data_org_key(paths))
    finally:
        fetcher.close()


def real_context() -> Context:
    return Context(
        lambda: datetime.now(timezone.utc), _refresh, lambda credits: OddsApi(odds_api_key(), credits))


class State:
    """Resultado de cada paso. Solo se usa para mostrarlo y para decidir cuándo reintentar las descargas."""

    def __init__(self, paths: Paths) -> None:
        self._file = paths.live / "status.json"
        self.data: dict[str, Any] = read_json(self._file) or {"steps": {}}

    def time(self, name: str) -> datetime | None:
        value = self.data.get(name)
        return datetime.fromisoformat(value) if value else None

    def set(self, name: str, when: datetime) -> None:
        self.data[name] = when.isoformat()

    def step(self, name: str, when: datetime, error: str | None) -> None:
        previous = self.data["steps"].get(name, {})
        self.data["steps"][name] = {
            "at": when.isoformat(), "ok": error is None, "error": error,
            "last_ok": when.isoformat() if error is None else previous.get("last_ok"),
        }

    def save(self) -> None:
        write_json(self._file, self.data)


def refresh_due(season: dict[str, Any] | None, state: State, now: datetime) -> bool:
    """Decide si hay que consultar el calendario y los resultados. Estas consultas no tienen costo."""
    tried, done = state.time("refresh_tried"), state.time("refresh_ok")
    if season is None or done is None:
        return tried is None or now - tried >= RETRY
    near = late = False
    for f in season["fixtures"]:
        if f["status"] in NOT_PLAYED:
            continue
        kickoff = datetime.fromisoformat(f["kickoff"])
        decision = decision_time(datetime.fromisoformat(f["day"]).date())
        near |= decision - WINDOW - BEFORE_WINDOW <= now < decision
        late |= f["status"] != "SCHEDULED" and kickoff + AFTER_MATCH <= now
    late |= bool(season["pending"])
    # Cerca de un cierre se reintenta más seguido.
    if tried is not None and now - tried < (RETRY_NEAR if near else RETRY) and tried > done:
        return False
    age = now - done
    return age >= DAILY or (near and age >= FRESH) or (late and age >= RESULT_EVERY)


def update_model(
    paths: Paths, protocol: Protocol, rules: dict[str, Any], forecaster: Forecaster, now: datetime
) -> bool:
    """Actualiza el modelo si cambiaron la fecha permitida o los resultados. No cambia la configuración."""
    if production.is_pinned(paths):
        return False
    cutoff = model_cutoff(now)
    try:
        active = production.load_active(paths, protocol)
        if (active.cutoff, active.data_version) == (cutoff, forecaster.data_version):
            return False
    except production.ModelError:
        if read_json(paths.models / "current.json") is not None:
            # El modelo activo está dañado: no se reemplaza en silencio.
            raise
    frozen = read_json(production.FROZEN)
    if frozen is None or frozen["protocol_files"] != protocol_module.fingerprints():
        raise production.ModelError("La configuración fijada no corresponde al protocolo")
    model = production.train(protocol, frozen, rules, forecaster.matches, cutoff, forecaster.data_version)
    pairs = [(f["home"], f["away"]) for f in forecaster.fixtures()[:60]]
    return production.activate(paths, protocol, rules, model, pairs, now)


def run_tick(paths: Paths, context: Context | None = None, *, force: bool = False) -> dict[str, Any]:
    """`force` actualiza los datos ahora, pero nunca adelanta ni repite una captura con costo.

    Debe usarse dentro del bloqueo entre procesos.
    """
    c = context or real_context()
    state = State(paths)
    summary: dict[str, Any] = {}

    def step(name: str, action: Callable[[], Any]) -> bool:
        try:
            summary[name] = action()
        except EXPECTED as e:
            state.step(name, c.clock(), str(e))
            log.error("%s: %s", name, e)
        except Exception as e:
            # El detalle de un error inesperado podría incluir datos privados: solo se guarda su tipo.
            state.step(name, c.clock(), f"Error inesperado: {type(e).__name__}")
            log.error("%s: error inesperado %s", name, type(e).__name__)
        else:
            state.step(name, c.clock(), None)
            return True
        finally:
            # Se guarda después de cada paso, por si la PC se apaga.
            state.save()
        return False

    state.set("started", c.clock())
    if force or refresh_due(read_json(paths.operational / "season.json"), state, c.clock()):
        state.set("refresh_tried", c.clock())

        def update_season() -> dict[str, int]:
            c.refresh(paths)
            data = rebuild(paths, Teams.load(paths.config))
            return {"results": len(data["results"]), "pending": len(data["pending"])}

        if step("season", update_season):
            state.set("refresh_ok", c.clock())

    loaded: dict[str, Any] = {}

    def load() -> str:
        loaded["protocol"] = protocol_module.load()
        loaded["rules"] = production.pilot_rules()
        loaded["forecaster"] = Forecaster(paths)
        return loaded["forecaster"].data_version

    if step("data", load):
        protocol, rules, forecaster = loaded["protocol"], loaded["rules"], loaded["forecaster"]
        ledger = open_ledger(paths)
        live = protocol["live"]
        # Primero el modelo: puede tardar y no debe quitar tiempo a una captura que ya empezó.
        step("model", lambda: update_model(paths, protocol, rules, forecaster, c.clock()))
        credits = CreditLedger(paths.live / "credits.sqlite")
        capturer = Capturer(RawStore(paths.live / "raw"), ledger, credits, lambda: c.api(credits), c.clock,
                            Teams.load(paths.config), live, rules)
        step("captures", lambda: dict(capturer.run(forecaster.fixtures(), forecaster.season["results"])))
        step("forecasts", lambda: save_forecasts(
            ledger, forecaster, production.load_active(paths, protocol), live, c.clock,
            pinned=production.is_pinned(paths)))
        step("history", lambda: dict(settle_history(ledger, forecaster, c.clock)))

        def following() -> None:
            # Una captura que ya se hizo o falló no es la siguiente, aunque su horario no haya terminado.
            done = capturer.started()
            confirmed = [f for f in forecaster.fixtures() if f["status"] == "TIMED"]
            n = next((t for t in targets(confirmed, rules) if t.end > c.clock() and t.id not in done), None)
            state.data["next_capture"] = n and {
                "purpose": n.purpose, "start": n.start.isoformat(), "end": n.end.isoformat()}

        # Si el historial está dañado, no se puede saber cuál es la siguiente.
        state.data["next_capture"] = None
        step("schedule", following)
    state.set("finished", c.clock())
    state.save()
    return summary
