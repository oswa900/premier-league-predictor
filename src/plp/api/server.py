"""API local y web. Solo acepta solicitudes hechas desde esta PC."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from plp.api.service import NotFound, Service
from plp.data.builds import DataError
from plp.data.rawstore import CorruptRaw
from plp.live.forecast import ForecastError
from plp.live.ledger import LedgerError
from plp.paths import PROJECT, Paths

HOST = "127.0.0.1"
PORT = 7171
DIST = PROJECT / "web" / "dist"

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}

log = logging.getLogger("plp.api")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_app(
    paths: Paths, *, port: int = PORT, clock: Callable[[], datetime] = _utc_now, dist: Path = DIST
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    service = Service(paths, clock)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}

    @app.middleware("http")
    async def protect(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # "Host" protege contra DNS rebinding. "Origin" y "Sec-Fetch-Site", contra solicitudes de otros sitios.
        origin = request.headers.get("origin")
        site = request.headers.get("sec-fetch-site")
        navigation = request.headers.get("sec-fetch-mode") == "navigate" and not request.url.path.startswith("/api/")
        if request.headers.get("host") not in hosts or (origin is not None and origin not in origins):
            response: Response = _error(403, "Solicitud no permitida")
        elif site not in (None, "same-origin", "none") and not navigation:
            response = _error(403, "Solicitud no permitida")
        elif request.method not in ("GET", "HEAD"):
            # Esta versión solo permite leer datos.
            response = _error(405, "Método no permitido")
        else:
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

    @app.exception_handler(NotFound)
    async def not_found(request: Request, e: NotFound) -> Response:
        return _error(404, str(e))

    async def unavailable(request: Request, e: Exception) -> Response:
        # Estos mensajes son propios y no incluyen rutas ni claves.
        return _error(503, str(e))

    for kind in (DataError, ForecastError, LedgerError, CorruptRaw):
        app.add_exception_handler(kind, unavailable)

    # Estas funciones no son "async": FastAPI las ejecuta en otro hilo y no bloquean las demás solicitudes.
    @app.get("/api/home")
    def home() -> dict[str, Any]:
        return service.home()

    @app.get("/api/matches/{match_id}")
    def match(match_id: str) -> dict[str, Any]:
        return service.match(match_id)

    @app.get("/api/history")
    def history() -> dict[str, Any]:
        return service.history()

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        return service.status()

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


def serve(paths: Paths, port: int = PORT) -> None:
    import uvicorn

    uvicorn.run(create_app(paths, port=port), host=HOST, port=port, log_level="warning", access_log=False,
                server_header=False, proxy_headers=False)
