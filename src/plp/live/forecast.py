"""Pronósticos de los próximos partidos, con una hora de decisión fija.

Este módulo lee los resultados recientes, incluidos los del periodo de prueba, para actualizar la fuerza de los equipos.
Solo calcula pronósticos: NO calcula métricas con esos resultados.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

from plp.data.builds import current, load_dev, load_sealed
from plp.data.reconcile import Match
from plp.fsio import canonical_json, read_json, sha256
from plp.live.ledger import Ledger
from plp.live.season import FDO
from plp.models.reference import EloParams, elo_probabilities, elo_ratings, frequency
from plp.paths import Paths
from plp.sources.parsers import LONDON, decision_cutoff

MODEL = "pilot-elo-1"
PARAMS = EloParams()
WINDOW = timedelta(hours=1)
"""Los pronósticos se guardan durante la hora anterior a la decisión."""

# Las decisiones anteriores no cuentan como perdidas: el historial todavía no existía.
PILOT_START = datetime(2026, 12, 1, tzinfo=timezone.utc)

# Solo estos estados tienen una hora confirmada y permiten un pronóstico evaluable.
CONFIRMED = {"TIMED"}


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


class Forecaster:
    """Carga los datos una vez y calcula los pronósticos de cualquier partido pendiente."""

    def __init__(self, paths: Paths) -> None:
        season = read_json(paths.operational / "season.json")
        if season is None:
            raise ForecastError("Falta actualizar la temporada actual")
        _, report = current(paths)
        history = [*load_dev(paths), *load_sealed(paths)]
        self.season: dict[str, Any] = season
        self.matches = combine(history, season)
        self.data_version = sha256(canonical_json(
            {"build": report["version"], "origin": season["origin"], "results": season["results"]}))[:16]
        self._ratings: dict[date, dict[str, float]] = {}
        self._frequency: dict[date, tuple[float, float, float]] = {}

    def fixtures(self) -> list[dict[str, Any]]:
        return list(self.season["fixtures"])

    def predict(self, home: str, away: str, day: date) -> dict[str, Any]:
        cutoff = decision_cutoff(day)
        if cutoff not in self._ratings:
            self._ratings[cutoff] = elo_ratings(self.matches, cutoff, PARAMS)
            self._frequency[cutoff] = frequency(self.matches, cutoff)
        ratings = self._ratings[cutoff]
        if home == away or home not in ratings or away not in ratings:
            raise ForecastError("Los equipos no son válidos o no tienen historial")
        difference = ratings[home] + PARAMS.home - ratings[away]
        return {
            "model": MODEL,
            "cutoff": cutoff.isoformat(),
            "elo": list(elo_probabilities(difference, PARAMS.draw)),
            "frequency": list(self._frequency[cutoff]),
            "ratings": {"home": ratings[home], "away": ratings[away], "home_advantage": PARAMS.home},
            # Qué cambiaría al quitar un solo dato. Es una comparación dentro del modelo, no una causa.
            "without_strength": list(elo_probabilities(PARAMS.home, PARAMS.draw)),
            "without_home": list(elo_probabilities(difference - PARAMS.home, PARAMS.draw)),
        }

    def problems(self, fixture: dict[str, Any]) -> list[str]:
        """Motivos por los que el pronóstico no tendría todos los datos que exige la regla D−2."""
        day = date.fromisoformat(fixture["day"])
        cutoff = decision_cutoff(day).isoformat()
        out = []
        if fixture["status"] not in CONFIRMED:
            out.append("El horario no está confirmado")
        # D−2 debe haber terminado en Londres antes de descargar los resultados.
        end = datetime.combine(decision_cutoff(day) + timedelta(days=1), time(0), LONDON)
        for source in ("wikipedia", FDO):
            if datetime.fromisoformat(self.season["origin"][source]["fetched_at"]) < end:
                out.append(f"Falta actualizar {source} después del {cutoff}")
        if any(p["day"] <= cutoff for p in self.season["pending"]):
            out.append(f"Hay resultados sin confirmar hasta el {cutoff}")
        unfinished = ("SCHEDULED", "TIMED", "IN_PLAY", "PAUSED", "SUSPENDED")
        if any(f["day"] <= cutoff and f["status"] in unfinished for f in self.season["fixtures"]):
            out.append(f"Hay partidos sin resultado hasta el {cutoff}")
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


def update_history(paths: Paths, clock: Callable[[], datetime]) -> Counter[str]:
    """Guarda pronósticos, registra los perdidos y cierra los terminados. Debe usarse dentro del bloqueo."""
    forecaster = Forecaster(paths)
    ledger = open_ledger(paths)
    done: Counter[str] = Counter()
    records = ledger.read()
    closed = {r["data"]["fixture"] for r in records if r["kind"] in ("forecast", "missed")}
    label = forecaster.season["season"]

    for f in forecaster.fixtures():
        decision = decision_time(date.fromisoformat(f["day"]))
        key = forecast_key(label, f["home"], f["away"], f["day"])
        if key in closed or not decision - WINDOW <= clock() < decision:
            continue
        data = {
            "fixture": key, "home": f["home"], "away": f["away"], "day": f["day"], "kickoff": f["kickoff"],
            "decision": decision.isoformat(), "phase": "pilot", "evaluable": False,
            "problems": forecaster.problems(f), "data_version": forecaster.data_version,
            "prediction": forecaster.predict(f["home"], f["away"], date.fromisoformat(f["day"])), "price": None,
        }
        # La hora se consulta de nuevo justo antes de guardar: el cálculo pudo terminar tarde.
        now = clock()
        if now < decision:
            ledger.append("forecast", data, now)
            closed.add(key)
            done["forecast"] += 1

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
        if moved or (waiting and waiting["status"] in ("POSTPONED", "CANCELLED", "AWARDED")):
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
