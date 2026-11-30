"""Comandos de consola: python -m plp <comando>."""

from __future__ import annotations

import argparse
import sys

from plp.data.rawstore import RawStore
from plp.lock import Busy, ProcessLock
from plp.paths import Paths, default_paths
from plp.sources.download import SOURCES
from plp.sources.http import Fetcher, FetchError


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plp", description="Probabilidades de la Premier League")
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="descarga los originales de las fuentes históricas")
    download.add_argument("--source", action="append", choices=list(SOURCES), help="se puede repetir")
    download.set_defaults(run=cmd_download, writes=True)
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
