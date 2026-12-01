"""Claves, escritura de archivos, bloqueo y control previo a los commits."""

from __future__ import annotations

import pickle
import socket
import subprocess
import sys

import pytest

from plp.fsio import canonical_json, read_json, sha256, write_atomic, write_json
from plp.lock import Busy, ProcessLock
from plp.secrets import MissingSecret, Secret, football_data_org_key, odds_api_key, read_property
from scripts import check_repo

# Clave falsa. Se arma por partes para que el control del repositorio no la confunda con una real.
FAKE = "abc123" * 5


def test_secret_is_never_shown():
    s = Secret(FAKE)
    assert FAKE not in f"{s} {s!r} {[s]}"
    assert s.redact(f"error con {FAKE}") == "error con [clave oculta]"
    with pytest.raises(TypeError):
        pickle.dumps(s)


def test_reads_key_and_ignores_comments(paths):
    f = paths.config / "local.properties"
    f.parent.mkdir()
    f.write_text(f"# FOOTBALL_DATA_ORG_KEY=no\nOTRA=x\nFOOTBALL_DATA_ORG_KEY = {FAKE}\n", encoding="utf-8")
    assert football_data_org_key(paths).reveal() == FAKE
    assert read_property(f, "NO_EXISTE") is None


def test_missing_keys_give_clear_errors(paths):
    with pytest.raises(MissingSecret, match="FOOTBALL_DATA_ORG_KEY"):
        football_data_org_key(paths)
    with pytest.raises(MissingSecret, match="THE_ODDS_API_KEY"):
        odds_api_key(paths.config / "no-existe.properties")


def test_atomic_write_replaces_and_leaves_no_temporary_files(paths):
    f = paths.processed / "dato.json"
    write_json(f, {"a": 1})
    write_json(f, {"a": "ñ"})
    assert read_json(f) == {"a": "ñ"}
    assert [p.name for p in f.parent.iterdir()] == ["dato.json"]


def test_failed_write_keeps_previous_file(paths, monkeypatch):
    f = paths.processed / "dato.bin"
    write_atomic(f, b"anterior")
    monkeypatch.setattr("plp.fsio.os.replace", lambda *a: (_ for _ in ()).throw(PermissionError()))
    monkeypatch.setattr("plp.fsio.time.sleep", lambda s: None)
    with pytest.raises(PermissionError):
        write_atomic(f, b"nuevo")
    assert f.read_bytes() == b"anterior"
    assert [p.name for p in f.parent.iterdir()] == ["dato.bin"]


def test_canonical_json_is_stable_and_rejects_nan():
    assert sha256(canonical_json({"b": 1, "a": 2})) == sha256(canonical_json({"a": 2, "b": 1}))
    with pytest.raises(ValueError):
        canonical_json({"a": float("nan")})


CHILD = """
import sys
sys.path.insert(0, sys.argv[2])
from pathlib import Path
from plp.lock import Busy, ProcessLock
try:
    with ProcessLock(Path(sys.argv[1])):
        print("libre")
except Busy:
    print("ocupado")
"""


def child_lock(path) -> str:
    src = str(check_repo.ROOT / "src")
    r = subprocess.run([sys.executable, "-c", CHILD, str(path), src], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def test_lock_works_between_processes(paths):
    with ProcessLock(paths.lock):
        assert child_lock(paths.lock) == "ocupado"
        with pytest.raises(Busy):
            with ProcessLock(paths.lock):
                pass
    assert child_lock(paths.lock) == "libre"


def test_lock_is_released_when_a_process_dies(paths):
    code = CHILD.replace('print("libre")', "import os; os._exit(3)")
    src = str(check_repo.ROOT / "src")
    r = subprocess.run([sys.executable, "-c", code, str(paths.lock), src])
    assert r.returncode == 3
    assert child_lock(paths.lock) == "libre"


def test_internet_is_blocked_in_tests():
    with pytest.raises(AssertionError, match="internet"):
        socket.create_connection(("example.com", 80), timeout=1)


@pytest.mark.parametrize("name", [
    "config/local.properties", "data/raw/x.json", "data/live/app.sqlite", "models/a.json", "logs/a.log",
    "reports/private/a.json", "notas.txt", ".env", "web/node_modules/x/index.json",
])
def test_private_paths_are_rejected(name):
    assert check_repo.check_path(name)


@pytest.mark.parametrize("name", [
    "src/plp/data/store.py", "src/plp/models/elo.py", "config/teams.csv", "config/local.properties.example",
    ".githooks/pre-commit", "requirements.lock", "docs/img/portada.png", "LICENSE", "Vispera.cmd",
])
def test_public_paths_are_allowed(name):
    assert check_repo.check_path(name) is None


def test_content_check_finds_secrets_and_personal_data():
    personal = "C:" + "\\Users\\" + "alguien\\x"
    email = "alguien" + "@" + "correo.mx"
    assert check_repo.check_blob("a.py", b"hola", []) == []
    assert check_repo.check_blob("a.py", f"x{FAKE}x".encode(), [FAKE.encode()])
    assert check_repo.check_blob("a.py", f"apiKey={FAKE}".encode(), [])
    assert check_repo.check_blob("a.py", f'"X-Auth-Token": "{FAKE}"'.encode(), [])
    assert check_repo.check_blob("a.md", personal.encode(), [])
    assert check_repo.check_blob("a.md", email.encode(), [])
    assert check_repo.check_blob("a.md", check_repo.EMAIL.encode(), []) == []
    # Una imagen también puede contener una clave en sus metadatos.
    assert check_repo.check_blob("a.png", FAKE.encode(), [FAKE.encode()])
    assert check_repo.check_blob("a.woff2", FAKE.encode(), [FAKE.encode()])


def test_attribution_is_rejected(tmp_path):
    f = tmp_path / "mensaje"
    f.write_text("Agrega datos\n\n" + "Co-Authored" + "-By: Alguien\n", encoding="utf-8")
    assert check_repo.check_message(str(f))
    f.write_text("Agrega datos\n", encoding="utf-8")
    assert check_repo.check_message(str(f)) == []
