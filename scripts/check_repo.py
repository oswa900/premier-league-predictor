"""Control previo a cada commit: identidad, archivos permitidos, claves y datos personales.

Uso:
    python scripts/check_repo.py            revisa lo que se va a incluir en el commit
    python scripts/check_repo.py --history  revisa también todos los commits

Nunca muestra el contenido sospechoso: solo el archivo y el motivo.
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "oswa900"
EMAIL = "184870813+oswa900@users.noreply.github.com"

ALLOWED = (
    ".gitignore", ".gitattributes", ".githooks/*", "pyproject.toml", "run.ps1", "Vispera.cmd", "LICENSE",
    "README.md", "PROGRESO.md",
    "requirements*.in", "requirements*.lock", "config/*.csv", "config/*.json",
    "config/local.properties.example", "docs/*.md", "docs/img/*.png", "reports/*.json", "reports/*.md",
    "scripts/*.py", "src/plp/*.py", "tests/*.py", "tests/fixtures/*",
    "web/.npmrc", "web/*.json", "web/*.html", "web/*.ts", "web/src/*", "web/public/*",
)
# Aunque el nombre coincida con un patrón permitido, estos archivos nunca se incluyen.
FORBIDDEN = ("config/local.properties", "*.local.properties", "*.sqlite*", "data/*", "models/*", "logs/*",
             "reports/private/*", "*/node_modules/*", "web/dist/*", ".env*")
MAX_BYTES = 2_000_000

PATTERNS = {
    "posible clave en una URL": re.compile(rb"(?i)api_?key=[A-Za-z0-9]{16,}"),
    "posible clave asignada": re.compile(rb"(?i)(THE_ODDS_API_KEY|FOOTBALL_DATA_ORG_KEY|X-Auth-Token)"
                                         rb"[\"']?\s*[=:]\s*[\"']?[A-Za-z0-9]{16,}"),
    "clave privada": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "ruta personal de Windows": re.compile(rb"(?i)[A-Z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+"),
    "ruta personal de Git Bash": re.compile(rb"(?i)/c/Users/[A-Za-z0-9._-]+"),
}
EMAIL_RE = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED_EMAIL = re.compile(rb"(?i)(@users\.noreply\.github\.com|@example\.(com|org))$")
ATTRIBUTION = re.compile(r"(?im)^\s*co-authored-by:|generated with .*claude|noreply@anthropic")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def local_secrets() -> list[bytes]:
    """Valores reales de las claves, solo para compararlos en memoria."""
    out = []
    for path in (ROOT / "config" / "local.properties",
                 ROOT.parent / "liga-mx-predictor" / "config" / "local.properties"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                value = line.split("=", 1)[1].strip()
                if len(value) >= 8:
                    out.append(value.encode())
    return out


def check_path(name: str) -> str | None:
    if any(fnmatch.fnmatchcase(name, p) for p in FORBIDDEN):
        return "archivo prohibido"
    if not any(fnmatch.fnmatchcase(name, p) for p in ALLOWED):
        return "archivo fuera de la lista permitida"
    return None


def check_blob(name: str, data: bytes, secrets: list[bytes]) -> list[str]:
    problems = []
    if len(data) > MAX_BYTES:
        problems.append("archivo demasiado grande")
    if any(s in data for s in secrets):
        problems.append("contiene una clave local")
    # En archivos binarios, los demás patrones darían falsas alarmas. Las claves locales ya se buscaron.
    if name.endswith((".png", ".woff2")):
        return problems
    for reason, pattern in PATTERNS.items():
        if pattern.search(data):
            problems.append(reason)
    # Los archivos de dependencias pueden incluir correos públicos de sus autores.
    if not name.endswith(("package-lock.json", ".lock")):
        if any(not ALLOWED_EMAIL.search(m) for m in EMAIL_RE.findall(data)):
            problems.append("posible correo personal")
    return problems


def check_staged(secrets: list[bytes]) -> list[str]:
    problems = []
    for who in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        ident = git("var", who).decode("utf-8", "replace")
        if not ident.startswith(f"{NAME} <{EMAIL}> "):
            problems.append(f"{who}: la identidad no es la acordada")
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").decode("utf-8").split("\0")
    for name in filter(None, names):
        reason = check_path(name)
        if reason:
            problems.append(f"{name}: {reason}")
        problems += [f"{name}: {p}" for p in check_blob(name, git("show", f":{name}"), secrets)]
    return problems


def check_history(secrets: list[bytes]) -> list[str]:
    problems = []
    for commit in git("rev-list", "--all").decode().split():
        fields = git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", commit).decode("utf-8", "replace")
        an, ae, cn, ce, body = fields.split("\0", 4)
        if (an, ae, cn, ce) != (NAME, EMAIL, NAME, EMAIL):
            problems.append(f"commit {commit[:8]}: la identidad no es la acordada")
        if ATTRIBUTION.search(body):
            problems.append(f"commit {commit[:8]}: incluye coautor o atribución")
        if any(s in body.encode() for s in secrets):
            problems.append(f"commit {commit[:8]}: el mensaje contiene una clave")
    for line in git("-c", "core.quotepath=off", "rev-list", "--objects", "--all").decode("utf-8").splitlines():
        oid, _, name = line.partition(" ")
        if not name or git("cat-file", "-t", oid).strip() != b"blob":
            continue
        reason = check_path(name)
        if reason:
            problems.append(f"historial, {name}: {reason}")
        problems += [f"historial, {name}: {p}" for p in check_blob(name, git("cat-file", "blob", oid), secrets)]
    return problems


def check_message(path: str) -> list[str]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return ["el mensaje incluye coautor o atribución"] if ATTRIBUTION.search(text) else []


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--message"]:
        problems = check_message(args[1])
    else:
        secrets = local_secrets()
        problems = check_staged(secrets)
        if "--history" in args:
            problems += check_history(secrets)
    for p in problems:
        print(f"BLOQUEADO  {p}", file=sys.stderr)
    if not problems:
        print("Control del repositorio: correcto")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
