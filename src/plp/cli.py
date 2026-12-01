"""Comandos de consola: python -m plp <comando>."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

from plp.api.service import Service
from plp.data.builds import DataError, publish
from plp.data.rawstore import CorruptRaw, RawStore
from plp.data.reconcile import build
from plp.data.teams import TeamError, Teams
from plp.data.managers import ManagerError
from plp.evaluation.protocol import ProtocolError, load as load_protocol
from plp.fsio import read_json, write_json
from plp.live.credits import CreditLedger, CreditsBlocked
from plp.live.forecast import ForecastError
from plp.live.ledger import LedgerError
from plp.live.production import ModelError, rollback, unpin
from plp.live.oddsapi import MARKETS, OddsApi, OddsApiError
from plp.live.season import SeasonError, rebuild, refresh
from plp.lock import Busy, ProcessLock
from plp.paths import Paths, default_paths
from plp.secrets import MissingSecret, football_data_org_key, odds_api_key
from plp.sources.download import SOURCES
from plp.sources.http import Fetcher, FetchError
from plp.sources.parsers import ParseError


def cmd_download(paths: Paths, args: argparse.Namespace) -> int:
    failed = False
    store = RawStore(paths.raw)
    fetcher = Fetcher()
    try:
        for name in args.source or list(SOURCES):
            try:
                print(f"{name}: {SOURCES[name](fetcher, store)}", flush=True)
            except FetchError as e:
                # Se conservan los originales anteriores y se continúa con las demás fuentes.
                print(f"{name}: ERROR. {e}", file=sys.stderr, flush=True)
                failed = True
    finally:
        fetcher.close()
    return 1 if failed else 0


def cmd_build(paths: Paths, args: argparse.Namespace) -> int:
    try:
        report = publish(paths, *build(RawStore(paths.raw), Teams.load(paths.config)))
    except (CorruptRaw, FileNotFoundError, ParseError, TeamError) as e:
        # No se llegó a publicar nada: sigue activa la versión anterior.
        print(f"Control de datos: FALLÓ. {e}", file=sys.stderr)
        return 1
    for problem in report["problems"]:
        print(f"  {problem}", file=sys.stderr)
    if not report["ok"]:
        print("Control de datos: FALLÓ. Se conserva la versión anterior.", file=sys.stderr)
        return 1
    counts, totals = report["counts"], report["totals"]
    print(f"Control de datos: correcto. Versión {report['version']}")
    print(f"  Desarrollo: {counts['dev']:,} partidos. Prueba y temporada actual: {counts['sealed']:,}")
    print(f"  Rechazados: {totals['rejected']}. Conflictos: {totals['conflicts']}. "
          f"Fechas por revisar: {len(report['reviews'])}")
    return 0


def cmd_season(paths: Paths, args: argparse.Namespace) -> int:
    failed = False
    if not args.offline:
        fetcher = Fetcher()
        try:
            refresh(paths, fetcher, football_data_org_key(paths))
        except (FetchError, MissingSecret) as e:
            print(f"Descarga: ERROR. {e}. Se usan los últimos originales.", file=sys.stderr)
            failed = True
        finally:
            fetcher.close()
    try:
        data = rebuild(paths, Teams.load(paths.config))
    except (CorruptRaw, ParseError, SeasonError, TeamError) as e:
        print(f"Temporada actual: FALLÓ. {e}. Se conserva la versión anterior.", file=sys.stderr)
        return 1
    print(f"Temporada {data['season']}: {len(data['results'])} resultados confirmados, "
          f"{len(data['pending'])} sin confirmar y {len(data['fixtures'])} partidos sin terminar")
    for reason, n in Counter(p["reason"] for p in data["pending"]).items():
        print(f"  {reason}: {n}")
    return 1 if failed else 0


def cmd_validate(paths: Paths, args: argparse.Namespace) -> int:
    # Se importa aquí para que los demás comandos no carguen los modelos.
    from plp.evaluation.validation import run_validation

    report = run_validation(paths, load_protocol(), workers=args.workers, log=lambda s: print(s, flush=True))
    selection = report["results"]["selection"]
    for s in selection["steps"]:
        print(f"  {s['challenger']} frente a {s['incumbent']}: {s['difference']:+.4f}, mejor en "
              f"{s['seasons_better']} de 5 temporadas. {'La reemplaza' if s['accepted'] else 'No la reemplaza'}")
    print(f"Elegida: {selection['configuration']['id']}. Huella de los resultados: {report['results_sha256'][:16]}")
    return 0


def cmd_freeze(paths: Paths, args: argparse.Namespace) -> int:
    from plp.evaluation.final_test import FROZEN, USAGE, build_frozen

    if (paths.reports / USAGE).exists():
        print("La prueba ya se usó: la configuración no se puede cambiar.", file=sys.stderr)
        return 1
    frozen = build_frozen(paths, load_protocol())
    write_json(paths.home / FROZEN, frozen)
    for name, m in frozen["models"].items():
        print(f"  {name}: {m['configuration']['id']}, temperaturas {m['temperatures']}")
    print("Configuración fijada. Haz un commit y súbelo antes de la prueba.")
    return 0


def cmd_test(paths: Paths, args: argparse.Namespace) -> int:
    from plp.evaluation.final_test import rehearse, run_final_test

    def log(text: str) -> None:
        print(text, flush=True)

    if args.rehearsal:
        r = rehearse(paths, load_protocol(), workers=args.workers, log=log)
        print(f"Ensayo correcto con {r['matches']['total']} partidos de desarrollo. No es una evaluación, y la "
              "prueba no se ha usado.")
        return 0
    if args.confirm != "UNA-SOLA-VEZ":
        print("La prueba solo se puede usar una vez. Para continuar: test --confirm UNA-SOLA-VEZ", file=sys.stderr)
        return 1
    report = run_final_test(paths, load_protocol(), workers=args.workers, log=log)
    h = report["results"]["hypothesis"]
    print(f"Prueba terminada. Hipótesis {'cumplida' if h['passed'] else 'NO cumplida'}. Límite superior: "
          f"{h['upper_bound']:+.5f}. El resultado completo está en reports/test.json.")
    return 0


MEXICO = ZoneInfo("America/Mexico_City")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mexico(value: str) -> str:
    return f"{datetime.fromisoformat(value).astimezone(MEXICO):%d/%m/%Y %H:%M}"


def _file_log(paths: Paths) -> None:
    """Guarda los errores en un archivo limitado a 1 MB y conserva tres copias. No incluye claves ni URLs."""
    logger = logging.getLogger("plp")
    if not logger.handlers:
        paths.logs.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(paths.logs / "vispera.log", maxBytes=1_000_000, backupCount=3,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def cmd_update(paths: Paths, args: argparse.Namespace) -> int:
    from plp.live.tick import run_tick

    _file_log(paths)
    # --auto solo hace lo que corresponde a esta hora. Sin esa opción, también actualiza los datos.
    run_tick(paths, force=not args.auto)
    steps = (read_json(paths.live / "status.json") or {}).get("steps", {})
    names = {"season": "Temporada", "data": "Datos", "model": "Modelo", "captures": "Capturas",
             "forecasts": "Pronósticos", "history": "Historial", "schedule": "Próxima captura"}
    for key, name in names.items():
        s = steps.get(key)
        if s and sys.stdout is not None:
            print(f"  {name}: {'correcto' if s['ok'] else 'ERROR. ' + s['error']} ({_mexico(s['at'])})")
    return 0 if all(s["ok"] for s in steps.values()) else 1


def cmd_rollback(paths: Paths, args: argparse.Namespace) -> int:
    if args.release:
        unpin(paths)
        print("El modelo volverá a actualizarse automáticamente.")
    else:
        print(f"Modelo activo: {rollback(paths, load_protocol())}. Se mantendrá hasta usar rollback --release.")
    return 0


def cmd_today(paths: Paths, args: argparse.Namespace) -> int:
    data = Service(paths, _now).home()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    labels = {"saved": "guardado", "preview": "vista previa", "missing": "sin pronóstico antes del cierre"}
    print("Hora del centro de México. Pronósticos piloto: no cuentan como evidencia. Sin apuesta.")
    for d in data["days"]:
        print(f"\n{d['day']} (fecha de Londres). Cierre: {_mexico(d['decision'])}")
        for m in d["matches"]:
            p = m["outcomes"]
            odds = " / ".join(f"{100 * x:.1f}%" for x in p) if p else "-"
            print(f"  {_mexico(m['kickoff'])[11:]}  {m['home']['name']} - {m['away']['name']}: {odds} "
                  f"({labels[m['state']]})")
            for problem in m["problems"]:
                print(f"         {problem}")
    print(f"\n{data['attribution']}. Solo para mayores de 18 años. Apostar puede hacerte perder dinero.")
    return 0


def cmd_history(paths: Paths, args: argparse.Namespace) -> int:
    data = Service(paths, _now).history()
    c = data["counts"]
    print(f"Historial sin cambios detectados. Pendientes: {c['pending']}. Cerrados: {c['closed']}. "
          f"Perdidos: {c['missed']}. Retirados: {c['withdrawn']}.")
    k = data["capture_counts"]
    print(f"Capturas de cuotas: {k['captured']} correctas, {k['failed']} fallidas y {k['missed']} perdidas.")
    for i in data["items"]:
        score = "-".join(map(str, i["score"])) if i["score"] else "sin resultado"
        print(f"  {i['day']}  {i['home']['name']} - {i['away']['name']}: {i['status']}, {score}")
    return 0


def cmd_serve(paths: Paths, args: argparse.Namespace) -> int:
    from plp.api.server import serve

    _file_log(paths)
    return serve(paths, args.port, browser=args.open)


def cmd_backup(paths: Paths, args: argparse.Namespace) -> int:
    from plp.live.backup import BackupError, create_backup

    try:
        b = create_backup(paths, args.folder, _now())
    except (BackupError, CorruptRaw) as e:
        print(f"Copia: FALLÓ. {e}", file=sys.stderr)
        return 1
    print(f"Copia comprobada: {b.folder}\n  {b.files} archivos y {b.records} registros del historial.\n"
          "  No la publiques: incluye datos que no se pueden redistribuir.")
    return 0


def cmd_odds_check(paths: Paths, args: argparse.Namespace) -> int:
    """Prueba la cobertura de mercados. Cuesta hasta 3 créditos del presupuesto de pruebas."""
    try:
        client = OddsApi(odds_api_key(), CreditLedger(paths.live / "credits.sqlite"))
        try:
            reply = client.odds("test")
        finally:
            client.close()
    except (MissingSecret, CreditsBlocked, OddsApiError) as e:
        print(f"Cuotas: {e}", file=sys.stderr)
        return 1
    # Primero se guarda el original. El análisis se puede repetir sin costo.
    entry = RawStore(paths.live / "raw").save(
        "the-odds-api", "odds.json", reply.public_url, reply.body, fetched_at=reply.received_at)
    usage = reply.usage
    print(f"Guardado {entry.sha256[:12]}. " + (
        f"Costo: {usage.last}. Cuenta: {usage.used} usados y {usage.remaining} disponibles." if usage
        else "La API no indicó el consumo."))
    events = json.loads(reply.body)
    print(f"{len(events)} partidos. Casas por partido (mínimo, mediana y máximo):")
    for market in (*MARKETS, "h2h_lay"):
        counts = sorted(sum(any(m["key"] == market for m in b["markets"]) for b in e["bookmakers"]) for e in events)
        if counts:
            print(f"  {market}: {counts[0]}, {counts[len(counts) // 2]}, {counts[-1]}")
    books: Counter[tuple[str, str]] = Counter()
    ages: list[float] = []
    lines: Counter[tuple[str, float]] = Counter()
    for e in events:
        for b in e["bookmakers"]:
            for m in b["markets"]:
                books[m["key"], b["key"]] += 1
                seen = datetime.fromisoformat(m["last_update"].replace("Z", "+00:00"))
                ages.append((reply.received_at - seen).total_seconds() / 60)
                if m["key"] in ("totals", "spreads"):
                    lines.update({(m["key"], abs(o["point"])) for o in m["outcomes"]})
    for market in MARKETS:
        top = ", ".join(f"{b} {n}" for (k, b), n in books.most_common() if k == market)
        print(f"  {market}, partidos por casa: {top or 'ninguna'}")
    print("  Líneas:", {f"{k} {p}": n for (k, p), n in sorted(lines.items())})
    if ages:
        ages.sort()
        print(f"  Antigüedad en minutos: mediana {ages[len(ages) // 2]:.1f}, máxima {ages[-1]:.1f}; "
              f"de más de 30 min: {sum(a > 30 for a in ages)} de {len(ages)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plp", description="Probabilidades de la Premier League")
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="descarga los originales de las fuentes históricas")
    download.add_argument("--source", action="append", choices=list(SOURCES), help="se puede repetir")
    download.set_defaults(run=cmd_download, writes=True)
    data = commands.add_parser("build", help="cruza los originales y aplica los controles de calidad")
    data.set_defaults(run=cmd_build, writes=True)
    odds = commands.add_parser("odds-check", help="prueba los mercados de cuotas (cuesta hasta 3 créditos)")
    odds.set_defaults(run=cmd_odds_check, writes=True)
    season = commands.add_parser("season", help="actualiza el calendario y los resultados de la temporada")
    season.add_argument("--offline", action="store_true", help="usa los últimos originales, sin descargar")
    season.set_defaults(run=cmd_season, writes=True)
    validate = commands.add_parser("validate", help="compara los modelos, solo con datos de desarrollo")
    validate.add_argument("--workers", type=int, help="cantidad de procesos; no cambia los resultados")
    validate.set_defaults(run=cmd_validate, writes=True)
    freeze = commands.add_parser("freeze", help="fija la configuración elegida antes de la prueba")
    freeze.set_defaults(run=cmd_freeze, writes=True)
    test = commands.add_parser("test", help="ejecuta la prueba de resultados, una sola vez")
    test.add_argument("--rehearsal", action="store_true", help="ensayo con datos de desarrollo; no usa la prueba")
    test.add_argument("--confirm", help="confirmación para usar la prueba")
    test.add_argument("--workers", type=int, help="cantidad de procesos; no cambia los resultados")
    test.set_defaults(run=cmd_test, writes=True)
    update = commands.add_parser("update", help="actualiza datos, modelo, capturas, pronósticos e historial")
    update.add_argument("--auto", action="store_true", help="solo hace lo que corresponde a esta hora")
    update.set_defaults(run=cmd_update, writes=True)
    back = commands.add_parser("rollback", help="vuelve al modelo anterior")
    back.add_argument("--release", action="store_true", help="permite que el modelo vuelva a actualizarse")
    back.set_defaults(run=cmd_rollback, writes=True)
    today = commands.add_parser("today", help="muestra los próximos partidos")
    today.add_argument("--json", action="store_true", help="muestra los mismos datos que recibe la web")
    today.set_defaults(run=cmd_today, writes=False)
    history = commands.add_parser("history", help="comprueba y muestra el historial")
    history.set_defaults(run=cmd_history, writes=False)
    server = commands.add_parser("serve", help="abre la web, solo en esta PC")
    server.add_argument("--port", type=int, default=7171)
    server.add_argument("--open", action="store_true", help="también abre el navegador")
    server.set_defaults(run=cmd_serve, writes=False)
    copy = commands.add_parser("backup", help="crea y comprueba una copia de seguridad de data/live")
    copy.add_argument("folder", type=Path, help="carpeta fuera del proyecto; se crea si no existe")
    copy.set_defaults(run=cmd_backup, writes=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    paths = default_paths()
    try:
        if not args.writes:
            return args.run(paths, args)
        with ProcessLock(paths.lock):
            return args.run(paths, args)
    except Busy as e:
        print(e, file=sys.stderr)
        return 2
    except (DataError, ForecastError, LedgerError, ManagerError, ModelError, ProtocolError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
