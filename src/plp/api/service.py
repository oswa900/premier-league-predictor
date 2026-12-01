"""Vistas del proyecto. La consola y la web usan este mismo servicio, así que muestran los mismos valores.

Este servicio solo lee archivos.
"""

from __future__ import annotations

import csv
import threading
from datetime import date, datetime, timedelta
from typing import Any, Callable, Sequence

from plp.data.builds import current
from plp.data.teams import Teams
from plp.evaluation import protocol as protocol_module
from plp.fsio import read_json
from plp.live import production
from plp.live.captures import match_captures, option_prices, quoted_options
from plp.live.credits import ACCOUNT_LIMIT, PROJECT_LIMIT, month_of, read_summary
from plp.live.forecast import NOT_PLAYED, Forecaster, decision_time, forecast_key, open_ledger
from plp.live.season import ATTRIBUTION
from plp.markets.settlement import Settlement, safe_value
from plp.paths import PROJECT, Paths

HORIZON = timedelta(days=14)
# Después de este tiempo, una cuota se muestra, pero no se usa para calcular el valor de una vista previa.
FRESH_PRICE = timedelta(hours=2)
MARKETS = (("h2h", "Resultado 1X2"), ("totals", "Más/menos de 2.5"), ("spreads", "Hándicap asiático"))


class NotFound(LookupError):
    """El partido o el equipo no existe."""


class BadRequest(ValueError):
    """La solicitud no es válida. El mensaje se puede mostrar."""


class Service:
    def __init__(self, paths: Paths, clock: Callable[[], datetime]) -> None:
        self._paths = paths
        self._clock = clock
        self._teams = Teams.load(paths.config)
        self._protocol = protocol_module.load()
        self._live = self._protocol["live"]
        self._lock = threading.RLock()
        self._forecaster: tuple[tuple[int, ...], Forecaster] | None = None
        self._model: tuple[int, production.Model] | None = None
        self._predictions: dict[tuple[Any, ...], dict[str, Any]] = {}

    # Partidos

    def home(self) -> dict[str, Any]:
        now = self._clock()
        f, records = self._load()
        matches = [self._match(x, f, records, now) for x in self._upcoming(f, now)]
        days = [
            {"day": day, "decision": decision_time(date.fromisoformat(day)).isoformat(),
             "matches": [_brief(m) for m in matches if m["day"] == day]}
            for day in sorted({m["day"] for m in matches})
        ]
        upcoming = [d for d in days if datetime.fromisoformat(d["decision"]) > now]
        return {
            "now": now.isoformat(),
            "next_decision": {
                "at": upcoming[0]["decision"], "day": upcoming[0]["day"], "matches": len(upcoming[0]["matches"]),
            } if upcoming else None,
            "days": days, "markets": self.markets(), "attribution": ATTRIBUTION, "updated": _updated(f),
            "captures": self._capture_notes(records),
        }

    def match(self, match_id: str) -> dict[str, Any]:
        f, records = self._load()
        for x in f.fixtures():
            if f"{x['home']}-{x['away']}" == match_id:
                m = self._match(x, f, records, self._clock())
                history = [
                    {"received": c["received"], "purpose": c["purpose"], "market": c["market"],
                     "book": c["book"], "quotes": c["quotes"]}
                    for c in match_captures(records, x["home"], x["away"], x["day"])
                ]
                return {**m, "captures": history, "recent": {
                    "home": self._recent(f, x["home"]), "away": self._recent(f, x["away"])},
                    "markets": self.markets(), "attribution": ATTRIBUTION, "updated": _updated(f)}
        raise NotFound("No hay un partido pendiente con esos equipos")

    def calendar(self) -> dict[str, Any]:
        f, _ = self._load()
        items = [
            *({**_fixture(x), "status": x["status"], "score": None} for x in f.season["fixtures"]),
            *({**_fixture(x), "status": "FINISHED", "score": [x["home_goals"], x["away_goals"]]}
              for x in f.season["results"]),
        ]
        items.sort(key=lambda x: (x["kickoff"], x["home"]))
        return {"season": f.season["season"], "attribution": ATTRIBUTION, "matches": [
            {**x, "home": self._team(x["home"]), "away": self._team(x["away"]), "id": f"{x['home']}-{x['away']}"}
            for x in items]}

    def forecasts(self) -> dict[str, Any]:
        """Todas las opciones de los próximos partidos con pronóstico."""
        now = self._clock()
        f, records = self._load()
        rows = []
        for x in self._upcoming(f, now):
            m = self._match(x, f, records, now)
            if m["prediction"] is None:
                continue
            for o in m["prediction"]["options"]:
                rows.append({
                    **{k: m[k] for k in ("id", "home", "away", "day", "kickoff", "state")},
                    "complete": not m["problems"], "option": o,
                })
        return {"items": rows, "markets": self.markets(), "attribution": ATTRIBUTION,
                "min_value": self._live["min_expected_value"]}

    # Tabla y equipos

    def table(self) -> dict[str, Any]:
        f, _ = self._load()
        label = f.season["season"]
        deductions = self._deductions(label)
        rows: dict[str, dict[str, Any]] = {
            t: {"team": self._team(t), "played": 0, "won": 0, "drawn": 0, "lost": 0, "for": 0, "against": 0,
                "deducted": sum(d["points"] for d in deductions if d["team"] == t), "points": 0}
            for t in self._season_teams(f)
        }
        for r in f.season["results"]:
            for team, own, other in ((r["home"], r["home_goals"], r["away_goals"]),
                                     (r["away"], r["away_goals"], r["home_goals"])):
                row = rows[team]
                row["played"] += 1
                row["for"] += own
                row["against"] += other
                row["won" if own > other else "drawn" if own == other else "lost"] += 1
        for row in rows.values():
            row["difference"] = row["for"] - row["against"]
            row["points"] = 3 * row["won"] + row["drawn"] - row["deducted"]
        ordered = sorted(
            rows.values(), key=lambda r: (-r["points"], -r["difference"], -r["for"], r["team"]["name"]))
        for i, row in enumerate(ordered, 1):
            row["position"] = i
        return {
            "season": label, "rows": ordered, "unconfirmed": len(f.season["pending"]), "updated": _updated(f),
            "deductions": [{**d, "team": self._team(d["team"])} for d in deductions], "attribution": ATTRIBUTION,
        }

    def teams(self) -> dict[str, Any]:
        f, _ = self._load()
        positions = {r["team"]["id"]: r for r in self.table()["rows"]}
        model = self._active()
        ids = self._season_teams(f)
        strength = production.strengths(model, ids)
        return {"items": sorted((
            {**self._team(t), "position": positions[t]["position"], "points": positions[t]["points"],
             "played": positions[t]["played"], "strength": strength.get(t)}
            for t in ids), key=lambda x: x["name"]),
            "model": {"configuration": model.configuration, "cutoff": model.cutoff.isoformat()}}

    def team(self, team_id: str) -> dict[str, Any]:
        f, _ = self._load()
        if team_id not in self._season_teams(f):
            raise NotFound("El equipo no juega esta temporada")
        table = next(r for r in self.table()["rows"] if r["team"]["id"] == team_id)
        pending = [x for x in self.calendar()["matches"]
                   if team_id in (x["home"]["id"], x["away"]["id"]) and x["score"] is None
                   and x["status"] not in NOT_PLAYED]
        return {
            "team": self._team(team_id), "table": table, "recent": self._recent(f, team_id, 10),
            "next": pending[:5],
            "strength": production.strengths(self._active(), self._season_teams(f)).get(team_id),
            "attribution": ATTRIBUTION,
        }

    def simulate(self, home: Any, away: Any) -> dict[str, Any]:
        """Partido hipotético con los datos del modelo activo. No se guarda en el historial."""
        f, _ = self._load()
        ids = self._season_teams(f)
        if home not in ids or away not in ids or home == away:
            raise BadRequest("Elige dos equipos distintos de esta temporada")
        model = self._active()
        prediction = self._predict(f, model, home, away, model.cutoff + timedelta(days=2), None)
        return {"home": self._team(home), "away": self._team(away),
                "prediction": self._priced(prediction, None, False)}

    # Historial, rendimiento y estado

    def history(self) -> dict[str, Any]:
        records = open_ledger(self._paths).read()
        rows: dict[str, dict[str, Any]] = {}
        for r in records:
            data = r["data"]
            if r["kind"] in ("forecast", "missed"):
                p = data.get("prediction")
                rows[data["fixture"]] = {
                    "fixture": data["fixture"], "day": data["day"], "home": self._team(data["home"]),
                    "away": self._team(data["away"]), "decision": data["decision"], "saved": r["at"],
                    "status": "pending" if r["kind"] == "forecast" else "missed", "score": None,
                    "corrected": False, "hit": None, "outcomes": p["outcomes"] if p else None,
                    "model": f"{p['model']} ({p['version']})" if p else None,
                    "priced": bool(data.get("price")), "reason": data.get("reason"),
                    "problems": data.get("problems", []),
                }
            elif r["kind"] == "result":
                row = rows[data["fixture"]]
                h, a = data["score"]
                happened = 0 if h > a else 1 if h == a else 2
                row.update(status="closed", score=data["score"], corrected=data["corrects"] is not None,
                           hit=max(range(3), key=lambda k: row["outcomes"][k]) == happened)
            elif r["kind"] == "withdrawn":
                # Un pronóstico retirado se conserva, pero no cuenta.
                rows[data["fixture"]].update(status="withdrawn", reason=data["reason"], hit=None)
        items = sorted(rows.values(), key=lambda x: (x["day"], x["fixture"]), reverse=True)
        counts = {s: sum(i["status"] == s for i in items) for s in ("pending", "closed", "missed", "withdrawn")}
        closed = [i for i in items if i["status"] == "closed"]
        kinds = {"capture": "captured", "capture_failed": "failed", "capture_missed": "missed"}
        captures = [
            {"at": r["at"], "target": r["data"]["target"], "purpose": r["data"]["purpose"],
             "status": kinds[r["kind"]], "reason": r["data"].get("reason"), "cost": r["data"].get("cost")}
            for r in records if r["kind"] in kinds
        ]
        return {
            "items": items, "counts": counts, "evaluable": 0,
            "hits": {"hit": sum(bool(i["hit"]) for i in closed), "total": len(closed)},
            "captures": captures[::-1],
            "capture_counts": {s: sum(c["status"] == s for c in captures) for s in kinds.values()},
        }

    def performance(self) -> dict[str, Any]:
        """Resumen de los informes guardados. No vuelve a calcular la prueba."""
        validation = read_json(PROJECT / "reports" / "validation.json")
        test = read_json(PROJECT / "reports" / "test.json")
        if validation is None or test is None:
            return {"available": False}
        v, t = validation["results"], test["results"]
        families = {
            k: {**{m: f["metrics"][m] for m in ("log_loss", "rps", "brier", "accuracy", "ece")},
                "selectable": f["selectable"],
                "without_pandemic": f["metrics"]["without_pandemic"]["log_loss"]}
            for k, f in v["families"].items()}
        models = {
            k: {**{m: x["metrics"][m] for m in ("log_loss", "rps", "brier", "accuracy", "ece")},
                "configuration": x["configuration"]["id"], "uncalibrated_log_loss": x["uncalibrated_log_loss"],
                "by_season": {s: {"log_loss": y["log_loss"], "matches": y["matches"]}
                              for s, y in x["metrics"]["by_season"].items()}}
            for k, x in t["models"].items()}
        return {
            "available": True, "matches": t["matches"], "hypothesis": t["hypothesis"],
            "comparisons": t["comparisons"], "models": models, "families": families,
            "selected_family": v["selection"]["family"], "steps": v["selection"]["steps"],
            "outer_matches": v["matches"]["outer"], "configurations": len(v["configurations"]),
            "market_comparison": t["market_comparison"], "goals": t["goals"],
            "commit": test["commit"], "markets": self.markets(),
        }

    def status(self) -> dict[str, Any]:
        now = self._clock()
        f, records = self._load()
        _, report = current(self._paths)
        season = f.season
        try:
            m = self._active()
            model: dict[str, Any] = {
                "ok": True, "configuration": m.configuration, "version": m.version, "cutoff": m.cutoff.isoformat(),
                "current": m.data_version == f.data_version, "pinned": production.is_pinned(self._paths)}
        except production.ModelError as e:
            model = {"ok": False, "error": str(e)}
        state = read_json(self._paths.live / "status.json") or {}
        return {
            "model": model, "data_version": f.data_version,
            "history": {"version": report["version"], "counts": report["counts"], "totals": report["totals"]},
            "season": {
                "label": season["season"], "results": len(season["results"]), "fixtures": len(season["fixtures"]),
                "pending": [{**p, "home": self._team(p["home"]), "away": self._team(p["away"])}
                            for p in season["pending"]],
            },
            "sources": season["origin"],
            "automation": {"last": state.get("finished"), "steps": state.get("steps", {}),
                           "next_capture": state.get("next_capture")},
            "credits": {**read_summary(self._paths.live / "credits.sqlite", month_of(now)),
                        "project_limit": PROJECT_LIMIT, "account_limit": ACCOUNT_LIMIT},
            "captures": self._capture_notes(records), "attribution": ATTRIBUTION,
        }

    def markets(self) -> list[dict[str, Any]]:
        """Estado de cada mercado. Sale del resultado de la prueba, no de un texto fijo."""
        test = read_json(PROJECT / "reports" / "test.json")
        if test is None:
            reason = "La prueba de resultados no está disponible"
        elif not test["results"]["hypothesis"]["passed"]:
            reason = "El modelo no superó la prueba de resultados"
        else:
            reason = "Los pronósticos son un piloto y no cuentan como evidencia"
        # Esta versión solo admite el piloto, así que ningún mercado puede cambiar de estado.
        production.pilot_rules()
        return [{"id": k, "name": n, "state": "none", "reason": reason} for k, n in MARKETS]

    # Partes internas

    def _load(self) -> tuple[Forecaster, list[dict[str, Any]]]:
        files = (self._paths.operational / "season.json", self._paths.processed / "current.json")
        stamp = tuple(x.stat().st_mtime_ns if x.exists() else 0 for x in files)
        with self._lock:
            if self._forecaster is None or self._forecaster[0] != stamp:
                self._forecaster = (stamp, Forecaster(self._paths))
                self._predictions.clear()
            forecaster = self._forecaster[1]
        return forecaster, open_ledger(self._paths).read()

    def _active(self) -> production.Model:
        pointer = self._paths.models / "current.json"
        stamp = pointer.stat().st_mtime_ns if pointer.exists() else 0
        with self._lock:
            if self._model is None or self._model[0] != stamp:
                self._model = (stamp, production.load_active(self._paths, self._protocol))
                self._predictions.clear()
            return self._model[1]

    def _predict(
        self, f: Forecaster, model: production.Model, home: str, away: str, day: date,
        capture: dict[str, Any] | None,
    ) -> dict[str, Any]:
        key = (model.version, f.data_version, home, away, day, capture["sha256"] if capture else None)
        with self._lock:
            if key not in self._predictions:
                self._predictions[key] = f.predict(model, self._live, home, away, day, quoted_options(capture))
            return self._predictions[key]

    def _season_teams(self, f: Forecaster) -> list[str]:
        return sorted({t for x in [*f.season["fixtures"], *f.season["results"]] for t in (x["home"], x["away"])})

    def _upcoming(self, f: Forecaster, now: datetime) -> list[dict[str, Any]]:
        return [x for x in f.fixtures() if x["status"] not in NOT_PLAYED
                and now - timedelta(hours=3) <= datetime.fromisoformat(x["kickoff"]) <= now + HORIZON]

    def _team(self, team: str) -> dict[str, str]:
        t = self._teams.by_id[team]
        return {"id": t.id, "name": t.name, "abbr": t.abbr}

    def _deductions(self, season: str) -> list[dict[str, Any]]:
        with open(self._paths.config / "deductions.csv", encoding="utf-8-sig", newline="") as file:
            return [{"team": r["team"], "points": int(r["points"]), "day": r["day"], "source": r["source"]}
                    for r in csv.DictReader(file) if r["season"] == season]

    def _recent(self, f: Forecaster, team: str, limit: int = 5) -> list[dict[str, Any]]:
        found = [r for r in f.season["results"] if team in (r["home"], r["away"])]
        out = []
        for r in sorted(found, key=lambda r: r["kickoff"], reverse=True)[:limit]:
            own, other = ((r["home_goals"], r["away_goals"]) if r["home"] == team
                          else (r["away_goals"], r["home_goals"]))
            out.append({"day": r["day"], "home": self._team(r["home"]), "away": self._team(r["away"]),
                        "score": [r["home_goals"], r["away_goals"]],
                        "result": "won" if own > other else "drawn" if own == other else "lost"})
        return out

    def _capture_notes(self, records: Sequence[dict[str, Any]]) -> dict[str, Any]:
        last = next((r for r in reversed(records) if r["kind"] == "capture"), None)
        problems = [
            {"target": r["data"]["target"], "purpose": r["data"]["purpose"], "reason": r["data"]["reason"],
             "missed": r["kind"] == "capture_missed"}
            for r in records if r["kind"] in ("capture_failed", "capture_missed")
        ]
        return {"last": last["data"]["received"] if last else None, "problems": problems[::-1][:5],
                "total_problems": len(problems)}

    def _match(
        self, x: dict[str, Any], f: Forecaster, records: Sequence[dict[str, Any]], now: datetime
    ) -> dict[str, Any]:
        day = date.fromisoformat(x["day"])
        decision = decision_time(day)
        key = forecast_key(f.season["season"], x["home"], x["away"], x["day"])
        record = next((r for r in records if r["kind"] == "forecast" and r["data"]["fixture"] == key), None)
        saved_at, prediction, problems, market = None, None, [], None
        if record is not None:
            # Se muestra exactamente lo que se guardó, aunque después cambien los datos, el modelo o las cuotas.
            state, saved_at, capture = "saved", record["at"], record["data"]["price"]
            problems = record["data"]["problems"]
            prediction = self._priced(record["data"]["prediction"], capture, True)
            market = capture["market"] if capture else None
        elif now < decision:
            state = "preview"
            captures = [c for c in match_captures(records, x["home"], x["away"], x["day"])
                        if datetime.fromisoformat(c["received"]) <= now]
            capture = captures[-1] if captures else None
            fresh = capture is not None and now - datetime.fromisoformat(capture["received"]) <= FRESH_PRICE
            model = self._active()
            problems = f.problems(x, model, pinned=production.is_pinned(self._paths))
            prediction = self._priced(self._predict(f, model, x["home"], x["away"], day, capture), capture, fresh)
            market = capture["market"] if capture else None
        else:
            # No se calcula después del cierre: parecería un pronóstico hecho a tiempo.
            state = "missing"
        return {
            "id": f"{x['home']}-{x['away']}", "home": self._team(x["home"]), "away": self._team(x["away"]),
            "day": x["day"], "kickoff": x["kickoff"], "status": x["status"], "decision": decision.isoformat(),
            "cutoff": (day - timedelta(days=2)).isoformat(), "state": state, "saved_at": saved_at,
            "prediction": prediction, "market": market, "problems": problems, "bet": None,
        }

    def _priced(
        self, prediction: dict[str, Any], capture: dict[str, Any] | None, usable: bool
    ) -> dict[str, Any]:
        """Agrega la cuota de cada opción y su valor esperado. Es una simulación, no una recomendación."""
        prices = option_prices(capture)
        options = []
        for o in prediction["options"]:
            price = prices.get((o["market"], o["selection"], o["line"]))
            s = Settlement(o["won"], o["returned"], o["lost"])
            value = safe = None
            if price is not None and usable:
                value = s.profit(price["odds"])
                safe = safe_value(s, price["odds"], self._live["price_haircut"])
            options.append({
                **o, "price": price, "value": value,
                # Solo indica si cumpliría la regla de la simulación. Ningún mercado está respaldado.
                "simulated": safe is not None and safe >= self._live["min_expected_value"],
            })
        return {**prediction, "options": options}


def _fixture(x: dict[str, Any]) -> dict[str, Any]:
    return {k: x[k] for k in ("home", "away", "day", "kickoff")}


def _brief(m: dict[str, Any]) -> dict[str, Any]:
    """La portada solo necesita las probabilidades principales."""
    p = m["prediction"]
    over = next(o for o in p["options"] if o["key"] == "totals:over:2.5")["probability"] if p else None
    return {**{k: v for k, v in m.items() if k not in ("prediction", "market")},
            "outcomes": p["outcomes"] if p else None, "over25": over}


def _updated(f: Forecaster) -> str:
    """Se usa la fuente más atrasada. openfootball no se actualiza durante la temporada."""
    return min(o["fetched_at"] for n, o in f.season["origin"].items() if n != "openfootball")
