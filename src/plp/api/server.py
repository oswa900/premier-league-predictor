"""API local y web. Solo acepta solicitudes hechas desde esta PC."""

from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

from plp.api.service import BadRequest, NotFound, Service
from plp.data.builds import DataError
from plp.data.rawstore import CorruptRaw
from plp.live.forecast import ForecastError
from plp.live.ledger import LedgerError
from plp.live.production import ModelError
from plp.lock import Busy, ProcessLock
from plp.paths import PROJECT, Paths

HOST = "127.0.0.1"
PORT = 7171
DIST = PROJECT / "web" / "dist"
MAX_BODY = 4096
COOLDOWN = timedelta(minutes=5)
TOKEN_HEADER = "x-vispera-token"

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}

log = logging.getLogger("plp.api")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _run_update(paths: Paths) -> dict[str, Any]:
    from plp.live.tick import run_tick

    return run_tick(paths, force=True)


class Updater:
    """Actualización manual en segundo plano. Usa el mismo bloqueo que la tarea automática."""

    def __init__(
        self, paths: Paths, clock: Callable[[], datetime], action: Callable[[Paths], Any]
    ) -> None:
        self._paths, self._clock, self._action = paths, clock, action
        self._lock = threading.Lock()
        self._running = False
        self._last: datetime | None = None
        self._error: str | None = None

    def status(self) -> dict[str, Any]:
        with self._lock:
            wait = 0
            if self._last is not None:
                wait = max(0, int((self._last + COOLDOWN - self._clock()).total_seconds()))
            return {"running": self._running, "error": self._error, "wait_seconds": wait}

    def start(self) -> tuple[int, str]:
        with self._lock:
            if self._running:
                return 409, "Ya hay una actualización en curso"
            if self._last is not None and self._clock() - self._last < COOLDOWN:
                return 429, "Espera unos minutos antes de volver a actualizar"
            self._running, self._last, self._error = True, self._clock(), None
        threading.Thread(target=self._run, daemon=True).start()
        return 202, "Actualización iniciada"

    def _run(self) -> None:
        error = None
        try:
            with ProcessLock(self._paths.lock):
                self._action(self._paths)
        except Busy as e:
            error = str(e)
        except Exception as e:
            log.error("Error al actualizar: %s", type(e).__name__)
            error = "La actualización falló. Revisa la página Datos"
        with self._lock:
            self._running, self._error = False, error


def create_app(
    paths: Paths, *, port: int = PORT, clock: Callable[[], datetime] = _utc_now, dist: Path = DIST,
    update: Callable[[Paths], Any] = _run_update,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    service = Service(paths, clock)
    updater = Updater(paths, clock, update)
    # Cambia cada vez que se abre Víspera. Otros sitios no pueden leerlo.
    token = secrets.token_urlsafe(32)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}
    actions = {"/api/update", "/api/simulate"}

    def problem(request: Request) -> Response | None:
        # "Host" protege contra DNS rebinding. "Origin" y "Sec-Fetch-Site", contra solicitudes de otros sitios.
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site")
        path = request.url.path
        navigation = request.headers.get("sec-fetch-mode") == "navigate" and not path.startswith("/api/")
        if request.headers.get("host") not in hosts or (origin is not None and origin not in origins):
            return _error(403, "Solicitud no permitida")
        if site not in (None, "same-origin", "none") and not navigation:
            return _error(403, "Solicitud no permitida")
        if request.method in ("GET", "HEAD"):
            return None
        if request.method != "POST" or path not in actions:
            return _error(405, "Método no permitido")
        given = request.headers.get(TOKEN_HEADER, "")
        # Las acciones siempre necesitan el origen y el token.
        if origin is None or not secrets.compare_digest(given.encode(), token.encode()):
            return _error(403, "Solicitud no permitida. Recarga la página")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return _error(415, "La solicitud debe ser JSON")
        length = request.headers.get("content-length", "")
        if not (length.isascii() and length.isdigit()):
            return _error(411, "Falta el tamaño de la solicitud")
        return _error(413, "La solicitud es demasiado grande") if int(length) > MAX_BODY else None

    @app.middleware("http")
    async def protect(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = problem(request)
        if response is None:
            try:
                response = await call_next(request)
            except Exception as e:
                # Solo se registra el tipo del error. El navegador no recibe detalles internos.
                log.error("Error interno: %s", type(e).__name__)
                response = _error(500, "Error interno")
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        return response

    # Estos mensajes son propios y no incluyen rutas ni claves.
    def handler(code: int) -> Callable[[Request, Exception], Awaitable[Response]]:
        async def handle(request: Request, e: Exception) -> Response:
            return _error(code, str(e))
        return handle

    app.add_exception_handler(NotFound, handler(404))
    app.add_exception_handler(BadRequest, handler(400))
    for kind in (DataError, ForecastError, LedgerError, CorruptRaw, ModelError):
        app.add_exception_handler(kind, handler(503))

    # Las consultas no son "async": FastAPI las ejecuta en otro hilo y no bloquean las demás.
    views: dict[str, Callable[[], dict[str, Any]]] = {
        "home": service.home, "calendar": service.calendar, "forecasts": service.forecasts,
        "table": service.table, "teams": service.teams, "history": service.history,
        "performance": service.performance, "status": service.status, "update": updater.status,
        "session": lambda: {"token": token},
    }

    @app.get("/api/matches/{match_id}")
    def match(match_id: str) -> dict[str, Any]:
        return service.match(match_id)

    @app.get("/api/teams/{team_id}")
    def team(team_id: str) -> dict[str, Any]:
        return service.team(team_id)

    @app.get("/api/{name}")
    def view(name: str) -> Any:
        return views[name]() if name in views else _error(404, "No existe")

    @app.post("/api/update")
    def start_update() -> Response:
        code, message = updater.start()
        return JSONResponse({"message": message} if code == 202 else {"error": message}, status_code=code)

    @app.post("/api/simulate")
    async def simulate(request: Request) -> Any:
        try:
            body = json.loads(await request.body())
        except ValueError:
            return _error(400, "La solicitud no es JSON válido")
        if not isinstance(body, dict) or set(body) != {"home", "away"} or not all(
                isinstance(v, str) for v in body.values()):
            return _error(400, "Elige el equipo local y el visitante")
        return await run_in_threadpool(service.simulate, body["home"], body["away"])

    @app.get("/{path:path}")
    def static(path: str) -> Response:
        if path.startswith("api/") or path == "api":
            return _error(404, "No existe")
        root = dist.resolve()
        file = (root / (path or "index.html")).resolve()
        if not file.is_relative_to(root) or not file.is_file() or file.suffix not in TYPES:
            if not (root / "index.html").is_file():
                return _error(503, "Falta compilar la web: ejecuta npm run build en la carpeta web")
            return _error(404, "No existe")
        return FileResponse(file, media_type=TYPES[file.suffix])

    return app


def _error(code: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=code)


def running(port: int) -> bool | None:
    """True si Víspera ya usa el puerto, False si lo usa otro programa y None si está libre."""
    import httpx

    try:
        socket.create_connection((HOST, port), timeout=1).close()
    except OSError:
        return None
    try:
        # No se usa el proxy: la consulta no debe salir de esta PC.
        data = httpx.get(f"http://{HOST}:{port}/api/update", timeout=5, trust_env=False).json()
        return isinstance(data, dict) and set(data) == {"running", "error", "wait_seconds"}
    except (httpx.HTTPError, ValueError):
        return False


def serve(
    paths: Paths, port: int = PORT, *, browser: bool = False, open_url: Callable[[str], Any] = webbrowser.open
) -> int:
    """Inicia la web. Con `browser`, también abre el navegador cuando el servidor está listo."""
    import uvicorn

    url = f"http://{HOST}:{port}/"
    current = running(port)
    if current is False:
        print(f"Otro programa usa el puerto {port}. Ciérralo o elige otro puerto con --port.", flush=True)
        return 1
    if current:
        print(f"Víspera ya está abierta en {url}", flush=True)
        if browser:
            open_url(url)
        return 0

    class Server(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets)
            if self.started:
                print(f"Víspera está abierta en {url}\nPara cerrarla, pulsa Ctrl+C o cierra esta ventana.", flush=True)
                if browser:
                    # En otro hilo: si el navegador tarda en abrir, el servidor debe seguir respondiendo.
                    threading.Thread(target=open_url, args=(url,), daemon=True).start()

    server = Server(uvicorn.Config(
        create_app(paths, port=port), host=HOST, port=port, log_level="warning", access_log=False,
        server_header=False, proxy_headers=False))
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    return 0 if server.started else 1
