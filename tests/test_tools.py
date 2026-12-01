"""Copia de seguridad y apertura de la web. Solo usa carpetas temporales y no abre el navegador de la PC."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from plp import cli
from plp.api.server import running, serve
from plp.data.rawstore import CorruptRaw, RawStore
from plp.fsio import write_json
from plp.live import backup as B
from plp.live.credits import CreditLedger, Usage, month_of
from plp.live.forecast import open_ledger
from plp.live.ledger import LedgerError
from plp.lock import ProcessLock
from plp.paths import PROJECT, Paths

NOW = datetime(2026, 12, 4, 18, 30, 5, tzinfo=timezone.utc)


# Copia de seguridad

@pytest.fixture
def live(paths) -> Paths:
    """data/live con historial, créditos, un original y el estado de la actualización."""
    for n in (1, 2):
        open_ledger(paths).append("capture_missed", {"target": f"decision:{n}"}, NOW)
    credits = CreditLedger(paths.live / "credits.sqlite")
    attempt = credits.reserve(3, "decision", Usage(9, 491, 0, NOW), NOW)
    credits.finish(attempt, "ok", Usage(12, 488, 3, NOW), NOW)
    RawStore(paths.live / "raw").save("the-odds-api", "odds.json", "https://example.com/odds", b"[1]", fetched_at=NOW)
    write_json(paths.live / "status.json", {"steps": {}})
    return paths


@pytest.fixture
def target(tmp_path) -> Path:
    # La carpeta no existe todavía e incluye espacios y acentos.
    return tmp_path / "Copias de Vísperá" / "diciembre"


def contents(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and p.name != B.CREDITS}


def test_backup_is_complete_and_can_be_restored(live, target, tmp_path):
    before = contents(live.live)
    result = B.create_backup(live, target, NOW)
    assert result.folder == target / "vispera-20261204-183005"
    assert (result.files, result.records) == (6, 2)
    assert contents(result.folder) == before == contents(live.live)
    assert [p.name for p in target.iterdir()] == [result.folder.name]

    restored = Paths(tmp_path / "restaurado")
    shutil.copytree(result.folder, restored.live)
    assert open_ledger(restored).read() == open_ledger(live).read()
    open_ledger(restored).append("capture_missed", {"target": "decision:3"}, NOW)
    assert len(open_ledger(restored).read()) == 3 and len(open_ledger(live).read()) == 2
    assert CreditLedger(restored.live / B.CREDITS).spent(month_of(NOW)) == 3
    store = RawStore(restored.live / "raw")
    assert store.read(store.entries()[0]) == b"[1]"


def test_each_backup_uses_a_new_folder(live, target):
    first = B.create_backup(live, target, NOW)
    saved = contents(first.folder)
    with pytest.raises(B.BackupError, match="Ya existe una copia"):
        B.create_backup(live, target, NOW)
    open_ledger(live).append("capture_missed", {"target": "decision:3"}, NOW)
    second = B.create_backup(live, target, NOW + timedelta(seconds=1))
    assert (first.records, second.records) == (2, 3)
    assert contents(first.folder) == saved
    assert sorted(target.iterdir()) == [first.folder, second.folder]


def test_backup_includes_credits_not_yet_in_the_main_file(live, target):
    """SQLite puede guardar los últimos cambios en un archivo auxiliar."""
    db = sqlite3.connect(live.live / B.CREDITS)
    try:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        with db:
            db.execute("UPDATE attempts SET actual = 4")
        assert (live.live / f"{B.CREDITS}-wal").stat().st_size > 0
        folder = B.create_backup(live, target, NOW).folder
        assert CreditLedger(folder / B.CREDITS).spent(month_of(NOW)) == 4
        assert list(folder.glob("*-wal")) == list(folder.glob("*-shm")) == []
    finally:
        db.close()


@pytest.mark.parametrize("inside", [".", "data", "data/live", "data/live/copias"])
def test_backup_is_never_created_inside_the_project(live, inside):
    before = contents(live.home)
    with pytest.raises(B.BackupError, match="fuera del proyecto"):
        B.create_backup(live, live.home / inside, NOW)
    assert contents(live.home) == before


@pytest.mark.parametrize("kind", ["carpeta", "archivo"])
def test_backup_is_never_created_inside_a_git_repository(live, tmp_path, kind):
    repo = tmp_path / "otro"
    repo.mkdir()
    # En una copia de trabajo adicional de Git, ".git" es un archivo.
    (repo / ".git").mkdir() if kind == "carpeta" else (repo / ".git").write_text("gitdir: x")
    with pytest.raises(B.BackupError, match="repositorio de Git"):
        B.create_backup(live, repo / "copias", NOW)
    assert not (repo / "copias").exists()


def test_damaged_data_is_not_backed_up(live, target):
    raw = next(p for p in (live.live / "raw" / "objects").rglob("*") if p.is_file())
    body = raw.read_bytes()
    raw.write_bytes(b"[2]")
    with pytest.raises(CorruptRaw):
        B.create_backup(live, target, NOW)
    raw.write_bytes(body)
    history = open_ledger(live).file
    history.write_bytes(history.read_bytes().replace(b"decision:1", b"decision:9"))
    with pytest.raises(LedgerError):
        B.create_backup(live, target, NOW)
    assert not target.exists()


def test_failed_copy_leaves_nothing_and_keeps_other_files(live, target, monkeypatch):
    target.mkdir(parents=True)
    (target / "mi archivo.txt").write_text("no tocar")
    calls = []

    def full_disk(fd):
        calls.append(fd)
        if len(calls) == 2:
            raise OSError(28, "No hay espacio en el disco")

    monkeypatch.setattr(B.os, "fsync", full_disk)
    with pytest.raises(B.BackupError, match="No hay espacio en el disco"):
        B.create_backup(live, target, NOW)
    assert [p.name for p in target.iterdir()] == ["mi archivo.txt"]


def test_wrong_copies_are_detected(live, target, monkeypatch):
    with monkeypatch.context() as m:
        # La primera huella es la de la copia y la segunda, la del original.
        values = iter(["copia", "original"])
        m.setattr(B, "sha256", lambda data: next(values))
        with pytest.raises(B.BackupError, match="no coincide con el original"):
            B.create_backup(live, target, NOW)
    real = B._check
    with monkeypatch.context() as m:
        m.setattr(B, "_check", lambda folder: real(folder)[:-1] if folder != live.live.resolve() else real(folder))
        with pytest.raises(B.BackupError, match="historial copiado"):
            B.create_backup(live, target, NOW)
    assert list(target.iterdir()) == []


def test_backup_needs_data_and_a_usable_folder(paths, tmp_path):
    with pytest.raises(B.BackupError, match="Todavía no hay datos"):
        B.create_backup(paths, tmp_path / "copias", NOW)
    paths.live.mkdir(parents=True)
    occupied = tmp_path / "archivo"
    occupied.write_text("no es una carpeta")
    with pytest.raises(B.BackupError, match="No se pudo usar esa carpeta"):
        B.create_backup(paths, occupied, NOW)
    assert occupied.read_text() == "no es una carpeta"


def test_backup_command_waits_for_no_other_update(live, target, monkeypatch, capsys):
    monkeypatch.setenv("PLP_HOME", str(live.home))
    with ProcessLock(live.lock):
        assert cli.main(["backup", str(target)]) == 2
    assert "Hay otra actualización en curso" in capsys.readouterr().err
    assert not target.exists()
    assert cli.main(["backup", str(target)]) == 0
    assert "6 archivos y 2 registros" in capsys.readouterr().out
    assert cli.main(["backup", str(live.home)]) == 1
    assert "fuera del proyecto" in capsys.readouterr().err


# Abrir la web

SERVE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import httpx
from plp.api.server import serve
from plp.paths import Paths

def open_url(url):
    # El servidor debe responder aunque esta función todavía no termine.
    status = httpx.get(url + "api/update", timeout=10, trust_env=False).status_code
    print(f"NAVEGADOR {url} {status}", flush=True)

sys.exit(serve(Paths(Path(sys.argv[2])), int(sys.argv[3]), browser=True, open_url=open_url))
"""


def free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_browser_opens_when_the_server_is_ready_and_only_one_server_runs(paths):
    shutil.copytree(PROJECT / "config", paths.config, ignore=shutil.ignore_patterns("local.properties"))
    port = free_port()
    url = f"http://127.0.0.1:{port}/"
    assert running(port) is None
    p = subprocess.Popen(
        [sys.executable, "-X", "utf8", "-c", SERVE, str(PROJECT / "src"), str(paths.home), str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    # Si el servidor se queda bloqueado, la prueba no debe esperar para siempre.
    timer = threading.Timer(60, p.kill)
    timer.start()
    try:
        lines = [p.stdout.readline().strip() for _ in range(3)]
        assert lines[0] == f"Víspera está abierta en {url}" and lines[2] == f"NAVEGADOR {url} 200"
        assert running(port) is True

        opened: list[str] = []
        assert serve(paths, port, browser=True, open_url=opened.append) == 0
        assert opened == [url]
        assert serve(paths, port, open_url=opened.append) == 0
        assert opened == [url] and p.poll() is None
    finally:
        timer.cancel()
        p.kill()
        p.wait(10)
        p.stdout.close()
    end = time.monotonic() + 10
    while running(port) is not None:
        assert time.monotonic() < end
        time.sleep(0.1)


@pytest.mark.parametrize("body", [b"hola", b"[]", b"3", b'{"running": false}'])
def test_another_program_is_not_mistaken_for_vispera(paths, capsys, body):
    class Other(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    other = HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        port, opened = other.server_port, []
        assert running(port) is False
        assert serve(paths, port, browser=True, open_url=opened.append) == 1
        assert opened == [] and f"Otro programa usa el puerto {port}" in capsys.readouterr().out
    finally:
        other.shutdown()
        other.server_close()


def test_double_click_file_explains_a_missing_installation(tmp_path):
    folder = tmp_path / "Víspera & pruebas"
    (folder / "src").mkdir(parents=True)
    shutil.copy(PROJECT / "Vispera.cmd", folder)
    body = (folder / "Vispera.cmd").read_bytes()
    assert body.isascii() and body.count(b"\n") == body.count(b"\r\n")
    # Al no haber teclado, "pause" termina de inmediato.
    r = subprocess.run(f'"{os.environ["COMSPEC"]}" /d /c ""{folder / "Vispera.cmd"}""', stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30)
    assert r.returncode == 1 and b"Falta instalar el proyecto" in r.stdout
