"""Pronósticos de los próximos partidos, con una hora de decisión fija.

Este módulo lee los resultados recientes, incluidos los que se usaron en la prueba, para actualizar el modelo. Solo
calcula pronósticos: NO calcula métricas con esos resultados.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Sequence

from plp.data.builds import current, load_dev, load_sealed
from plp.data.reconcile import Match
from plp.fsio import canonical_json, read_json, sha256
from plp.live.captures import decision_capture, quoted_options
from plp.live.ledger import Ledger
from plp.live.production import Model, predict
from plp.live.season import FDO
from plp.models.reference import frequency
from plp.paths import Paths
from plp.sources.parsers import LONDON, decision_cutoff

WINDOW = timedelta(hours=1)
"""Los pronósticos se guardan durante la hora anterior a la decisión."""

# Las decisiones anteriores no cuentan como perdidas: el historial todavía no existía.
PILOT_START = datetime(2026, 12, 1, tzinfo=timezone.utc)

# Solo estos estados tienen una hora confirmada.
CONFIRMED = {"TIMED"}
NOT_PLAYED = ("POSTPONED", "CANCELLED", "AWARDED")


class ForecastError(RuntimeError):
    """No se puede calcular el pronóstico."""


@dataclass(frozen=True)
class Recent:
    """Resultado confirmado de la temporada actual."""

    league: str
    day: date
    home: str
    away: str
    home_goals: int
    away_goals: int


def decision_time(day: date) -> datetime:
    """18:00 de Londres del día anterior al partido, en UTC."""
    return datetime.combine(day - timedelta(days=1), time(18), LONDON).astimezone(timezone.utc)


def model_cutoff(now: datetime) -> date:
    """Última fecha permitida para los partidos de mañana: es D−2."""
    return now.astimezone(LONDON).date() - timedelta(days=1)


class Forecaster:
    """Datos del flujo en vivo y reglas para usarlos."""

    def __init__(self, paths: Paths) -> None:
        season = read_json(paths.operational / "season.json")
        if season is None:
            raise ForecastError("Falta actualizar la temporada actual")
        _, report = current(paths)
        self.season: dict[str, Any] = season
        self.matches = combine([*load_dev(paths), *load_sealed(paths)], season)
        # Una descarga nueva con los mismos resultados no cambia el modelo.
        self.data_version = sha256(canonical_json(
            {"build": report["version"], "results": season["results"]}))[:16]
        self._frequency: dict[date, tuple[float, float, float]] = {}

    def fixtures(self) -> list[dict[str, Any]]:
        return list(self.season["fixtures"])

    def predict(
        self, model: Model, live: dict[str, Any], home: str, away: str, day: date,
        extra: Sequence[tuple[str, str, float | None]] = (),
    ) -> dict[str, Any]:
        # La frecuencia usa la misma fecha que el modelo, para comparar con los mismos datos.
        if model.cutoff not in self._frequency:
            self._frequency[model.cutoff] = frequency(self.matches, model.cutoff)
        return {**predict(model, home, away, day, live, extra=extra),
                "frequency": list(self._frequency[model.cutoff])}

    def data_problems(self, fixture: dict[str, Any]) -> list[str]:
        """Motivos por los que faltan datos exigidos por la regla D−2."""
        day = date.fromisoformat(fixture["day"])
        cutoff = decision_cutoff(day).isoformat()
        out = []
        if fixture["status"] not in CONFIRMED:
            out.append("El horario no está confirmado")
        # D−2 debe haber terminado en Londres antes de descargar los resultados.
        end = datetime.combine(decision_cutoff(day) + timedelta(days=1), time(0), LONDON)
        for source in ("wikipedia", FDO):
            if datetime.fromisoformat(self.season["origin"][source]["fetched_at"]) < end:
                name = "Wikipedia" if source == "wikipedia" else source
                out.append(f"Falta actualizar {name} después del {cutoff}")
        if any(p["day"] <= cutoff for p in self.season["pending"]):
            out.append(f"Hay resultados sin confirmar hasta el {cutoff}")
        unfinished = ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "SUSPENDED")
        if any(f["day"] <= cutoff and f["status"] in unfinished for f in self.season["fixtures"]):
            out.append(f"Hay partidos sin resultado hasta el {cutoff}")
        return out

    def problems(self, fixture: dict[str, Any], model: Model, *, pinned: bool) -> list[str]:
        out = self.data_problems(fixture)
        if model.cutoff != decision_cutoff(date.fromisoformat(fixture["day"])):
            out.append(f"El modelo usa datos hasta el {model.cutoff}")
        elif model.data_version != self.data_version:
            out.append("El modelo no incluye los últimos resultados")
        if pinned:
            out.append("Se usa una versión anterior del modelo")
        return out


def combine(history: list[Match], season: dict[str, Any]) -> list[Match | Recent]:
    """Usa los resultados confirmados para la Premier actual y los históricos para lo demás, sin repetir partidos."""
    label = season["season"]
    recent = [
        Recent("PL", date.fromisoformat(r["day"]), r["home"], r["away"], r["home_goals"], r["away_goals"])
        for r in season["results"]
    ]
    known = {(m.home, m.away): m for m in recent}
    for m in history:
        # Todo resultado histórico de esta temporada debe coincidir con el actual.
        if m.league == "PL" and m.season == label:
            r = known.get((m.home, m.away))
            if r is None or (r.day, r.home_goals, r.away_goals) != (m.day, m.home_goals, m.away_goals):
                raise ForecastError("Los datos históricos y los de la temporada actual no coinciden")
    # La Championship 2026-27 termina en septiembre: usarla a medias daría un nivel desactualizado.
    return [*(m for m in history if m.season != label), *recent]


def forecast_key(season: str, home: str, away: str, day: str) -> str:
    """Incluye la fecha: si el partido cambia de día, necesita otro pronóstico."""
    return f"{season}:{home}:{away}:{day}"


def open_ledger(paths: Paths) -> Ledger:
    return Ledger(paths.live / "history")


def save_forecasts(
    ledger: Ledger, forecaster: Forecaster, model: Model, live: dict[str, Any], clock: Callable[[], datetime],
    *, pinned: bool,
) -> int:
    """Guarda los pronósticos que se cierran en la próxima hora. Debe usarse dentro del bloqueo."""
    records = ledger.read()
    closed = {r["data"]["fixture"] for r in records if r["kind"] in ("forecast", "missed")}
    saved = 0
    for f in forecaster.fixtures():
        day = date.fromisoformat(f["day"])
        decision = decision_time(day)
        key = forecast_key(forecaster.season["season"], f["home"], f["away"], f["day"])
        if key in closed or f["status"] in NOT_PLAYED or not decision - WINDOW <= clock() < decision:
            continue
        capture = decision_capture(records, f["home"], f["away"], f["day"], decision)
        data = {
            "fixture": key, "home": f["home"], "away": f["away"], "day": f["day"], "kickoff": f["kickoff"],
            "decision": decision.isoformat(), "phase": "pilot", "evaluable": False,
            "problems": forecaster.problems(f, model, pinned=pinned), "data_version": forecaster.data_version,
            "origin": forecaster.season["origin"],
            "prediction": forecaster.predict(model, live, f["home"], f["away"], day, quoted_options(capture)),
            "price": capture,
        }
        # La hora se consulta de nuevo justo antes de guardar: el cálculo pudo terminar tarde.
        now = clock()
        if now < decision:
            ledger.append("forecast", data, now)
            closed.add(key)
            saved += 1
    return saved


def settle_history(
    ledger: Ledger, forecaster: Forecaster, clock: Callable[[], datetime]
) -> Counter[str]:
    """Registra los pronósticos perdidos, retirados y cerrados. Debe usarse dentro del bloqueo."""
    done: Counter[str] = Counter()
    records = ledger.read()
    label = forecaster.season["season"]
    closed = {r["data"]["fixture"] for r in records if r["kind"] in ("forecast", "missed")}
    everything = [*forecaster.season["fixtures"], *forecaster.season["results"]]
    for f in sorted(everything, key=lambda x: (x["day"], x["home"])):
        decision = decision_time(date.fromisoformat(f["day"]))
        key = forecast_key(label, f["home"], f["away"], f["day"])
        # Los aplazados y cancelados no tienen una fecha válida, así que no hay nada que se haya perdido.
        if key in closed or f.get("status") in ("POSTPONED", "CANCELLED"):
            continue
        if PILOT_START <= decision <= clock():
            ledger.append("missed", {
                "fixture": key, "home": f["home"], "away": f["away"], "day": f["day"],
                "decision": decision.isoformat(), "reason": "No se guardó un pronóstico antes del cierre",
            }, clock())
            closed.add(key)
            done["missed"] += 1

    results = {(r["home"], r["away"]): r for r in forecaster.season["results"]}
    pending = {(f["home"], f["away"]): f for f in forecaster.season["fixtures"]}
    settled: dict[str, dict[str, Any]] = {}
    withdrawn: set[str] = set()
    for r in records:
        if r["kind"] == "result":
            settled[r["data"]["fixture"]] = r["data"]
        elif r["kind"] == "withdrawn":
            withdrawn.add(r["data"]["fixture"])
    for r in records:
        if r["kind"] != "forecast" or r["data"]["fixture"] in withdrawn:
            continue
        f, pair = r["data"], (r["data"]["home"], r["data"]["away"])
        final, waiting = results.get(pair), pending.get(pair)
        moved = (final or waiting or f)["day"] != f["day"]
        if moved or (waiting and waiting["status"] in NOT_PLAYED):
            reason = "El partido cambió de fecha" if moved else "El partido no se jugó en la fecha prevista"
            ledger.append("withdrawn", {"fixture": f["fixture"], "reason": reason}, clock())
            done["withdrawn"] += 1
        elif final:
            score = [final["home_goals"], final["away_goals"]]
            before = settled.get(f["fixture"])
            # Si el marcador se corrige, se agrega otro registro y se conserva el anterior.
            if before is None or before["score"] != score:
                ledger.append("result", {
                    "fixture": f["fixture"], "score": score, "sources": final["sources"],
                    "corrects": before["score"] if before else None,
                }, clock())
                done["result"] += 1
    return done
