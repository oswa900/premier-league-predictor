"""Vistas del proyecto. La consola y la web usan este mismo servicio, así que muestran los mismos valores."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable

from plp.data.builds import current
from plp.data.teams import Teams
from plp.live.forecast import MODEL, Forecaster, decision_time, forecast_key, open_ledger
from plp.live.season import ATTRIBUTION
from plp.paths import Paths

HORIZON = timedelta(days=14)
STAGE_A = 380
MARKETS = (("h2h", "Resultado 1X2"), ("totals", "Más/menos de 2.5"), ("spreads", "Hándicap asiático"))


class NotFound(LookupError):
    """El partido no existe o ya no está pendiente."""


class Service:
    def __init__(self, paths: Paths, clock: Callable[[], datetime]) -> None:
        self._paths = paths
        self._clock = clock
        self._teams = Teams.load(paths.config)
        self._cache: tuple[tuple[int, ...], Forecaster] | None = None

    def home(self) -> dict[str, Any]:
        now = self._clock()
        forecaster, saved = self._load()
        matches = [
            self._match(f, forecaster, saved, now) for f in forecaster.fixtures()
            if f["status"] not in ("POSTPONED", "CANCELLED", "AWARDED")
            and now - timedelta(hours=3) <= datetime.fromisoformat(f["kickoff"]) <= now + HORIZON
        ]
        days = []
        for day in sorted({m["day"] for m in matches}):
            days.append({
                "day": day, "decision": decision_time(date.fromisoformat(day)).isoformat(),
                "matches": [m for m in matches if m["day"] == day],
            })
        upcoming = [d for d in days if datetime.fromisoformat(d["decision"]) > now]
        return {
            "now": now.isoformat(),
            "next_decision": {
                "at": upcoming[0]["decision"], "day": upcoming[0]["day"], "matches": len(upcoming[0]["matches"]),
            } if upcoming else None,
            "days": days,
            "markets": self.markets(),
            "attribution": ATTRIBUTION,
            "updated": self._updated(forecaster),
        }

    def match(self, match_id: str) -> dict[str, Any]:
        forecaster, saved = self._load()
        for f in forecaster.fixtures():
            if f"{f['home']}-{f['away']}" == match_id:
                return {
                    **self._match(f, forecaster, saved, self._clock()),
                    "markets": self.markets(), "attribution": ATTRIBUTION, "updated": self._updated(forecaster),
                }
        raise NotFound("No hay un partido pendiente con esos equipos")

    def history(self) -> dict[str, Any]:
        rows: dict[str, dict[str, Any]] = {}
        for r in open_ledger(self._paths).read():
            data = r["data"]
            if r["kind"] in ("forecast", "missed"):
                rows[data["fixture"]] = {
                    "fixture": data["fixture"], "day": data["day"], "home": self._team(data["home"]),
                    "away": self._team(data["away"]), "decision": data["decision"], "saved": r["at"],
                    "status": "pending" if r["kind"] == "forecast" else "missed", "score": None, "corrected": False,
                    "model": data.get("prediction", {}).get("model"), "phase": data.get("phase"),
                    "evaluable": data.get("evaluable", False), "reason": data.get("reason"),
                    "problems": data.get("problems", []), "elo": data.get("prediction", {}).get("elo"),
                    "price": data.get("price"),
                }
            elif r["kind"] == "result":
                rows[data["fixture"]].update(
                    status="closed", score=data["score"], corrected=data["corrects"] is not None)
            elif r["kind"] == "withdrawn":
                # Un pronóstico retirado se conserva, pero no cuenta.
                rows[data["fixture"]].update(status="withdrawn", reason=data["reason"])
        items = sorted(rows.values(), key=lambda x: (x["day"], x["fixture"]), reverse=True)
        counts = {s: sum(i["status"] == s for i in items) for s in ("pending", "closed", "missed", "withdrawn")}
        return {"items": items, "counts": counts, "verified": True}

    def status(self) -> dict[str, Any]:
        forecaster, _ = self._load()
        _, report = current(self._paths)
        season = forecaster.season
        return {
            "model": MODEL,
            "data_version": forecaster.data_version,
            "history": {"version": report["version"], "counts": report["counts"], "totals": report["totals"]},
            "season": {
                "label": season["season"], "results": len(season["results"]), "pending": season["pending"],
                "fixtures": len(season["fixtures"]),
            },
            "sources": season["origin"],
            "attribution": ATTRIBUTION,
        }

    def markets(self) -> list[dict[str, Any]]:
        """Los pronósticos piloto no cuentan. El bloque A todavía no existe, así que su total es 0."""
        evaluable = sum(
            r["kind"] == "forecast" and r["data"]["evaluable"] for r in open_ledger(self._paths).read())
        if evaluable:
            # Esta versión no sabe contar evidencia por mercado: es mejor detenerse que mostrar una cifra falsa.
            raise RuntimeError("Hay pronósticos evaluables, pero esta versión no puede contarlos")
        return [
            {"id": k, "name": n, "state": "none", "block": "A", "count": 0, "target": STAGE_A,
             "reason": "La prueba con cuotas todavía no empieza"}
            for k, n in MARKETS
        ]

    # Partes internas

    def _load(self) -> tuple[Forecaster, dict[str, dict[str, Any]]]:
        files = (self._paths.operational / "season.json", self._paths.processed / "current.json")
        stamp = tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in files)
        if self._cache is None or self._cache[0] != stamp:
            self._cache = (stamp, Forecaster(self._paths))
        saved = {r["data"]["fixture"]: r for r in open_ledger(self._paths).read() if r["kind"] == "forecast"}
        return self._cache[1], saved

    def _team(self, team: str) -> dict[str, str]:
        t = self._teams.by_id[team]
        return {"id": t.id, "name": t.name, "abbr": t.abbr}

    def _match(
        self, f: dict[str, Any], forecaster: Forecaster, saved: dict[str, dict[str, Any]], now: datetime
    ) -> dict[str, Any]:
        day = date.fromisoformat(f["day"])
        decision = decision_time(day)
        record = saved.get(forecast_key(forecaster.season["season"], f["home"], f["away"], f["day"]))
        if record is not None:
            # Se muestra exactamente lo que se guardó, aunque después cambien los datos.
            state, prediction = "saved", record["data"]["prediction"]
            problems, saved_at = record["data"]["problems"], record["at"]
        elif now < decision:
            state, saved_at = "preview", None
            prediction, problems = forecaster.predict(f["home"], f["away"], day), forecaster.problems(f)
        else:
            # No se calcula después del cierre: parecería un pronóstico hecho a tiempo.
            state, prediction, problems, saved_at = "missing", None, [], None
        return {
            "id": f"{f['home']}-{f['away']}", "home": self._team(f["home"]), "away": self._team(f["away"]),
            "day": f["day"], "kickoff": f["kickoff"], "status": f["status"], "decision": decision.isoformat(),
            "cutoff": (day - timedelta(days=2)).isoformat(), "state": state, "saved_at": saved_at,
            "prediction": prediction, "problems": problems, "bet": None,
        }

    def _updated(self, forecaster: Forecaster) -> str:
        return min(o["fetched_at"] for n, o in forecaster.season["origin"].items() if n != "openfootball")

