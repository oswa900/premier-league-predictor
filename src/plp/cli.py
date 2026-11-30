"""Comandos de consola: python -m plp <comando>."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime

from plp.data.builds import publish
from plp.data.rawstore import CorruptRaw, RawStore
from plp.data.reconcile import build
from plp.data.teams import TeamError, Teams
from plp.live.credits import CreditLedger, CreditsBlocked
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
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    paths = default_paths()
    if not args.writes:
        return args.run(paths, args)
    try:
        with ProcessLock(paths.lock):
            return args.run(paths, args)
    except Busy as e:
        print(e, file=sys.stderr)
        return 2
