"""Comandos de consola: python -m plp <comando>."""

from __future__ import annotations

import argparse
import sys

from plp.data.builds import publish
from plp.data.rawstore import CorruptRaw, RawStore
from plp.data.reconcile import build
from plp.data.teams import TeamError, Teams
from plp.lock import Busy, ProcessLock
from plp.paths import Paths, default_paths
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plp", description="Probabilidades de la Premier League")
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="descarga los originales de las fuentes históricas")
    download.add_argument("--source", action="append", choices=list(SOURCES), help="se puede repetir")
    download.set_defaults(run=cmd_download, writes=True)
    data = commands.add_parser("build", help="cruza los originales y aplica los controles de calidad")
    data.set_defaults(run=cmd_build, writes=True)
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
