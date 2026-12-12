"""Compose the local FastAPI server used by the CLI and desktop executable."""

import asyncio
import hmac
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from applemusic import __version__
from applemusic.web.routers import auth, bilibili, diagnostics, ingestion, library, local, matching, sync
from applemusic.web.runtime import EngineProvider, WebRuntime, token_hash as _get_token_hash

if getattr(sys, "frozen", False):
    STATIC_DIR = Path(sys._MEIPASS) / "applemusic" / "web" / "static"
    if not STATIC_DIR.exists():
        STATIC_DIR = Path(sys._MEIPASS) / "static"
else:
    STATIC_DIR = Path(__file__).parent / "static"


async def desktop_window_session(websocket: WebSocket):
    lifecycle = getattr(websocket.app.state, "desktop_lifecycle", None)
    token = websocket.cookies.get("app_token", "")
    expected = getattr(websocket.app.state, "session_token", SESSION_API_TOKEN)
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    origin = f"{scheme}://{websocket.headers.get('host', '')}"
    if (lifecycle is None or not hmac.compare_digest(token, expected)
            or websocket.headers.get("origin") != origin):
        await websocket.close(code=1008)
        return
    if not lifecycle.connected():
        await websocket.close(code=1001)
        return
    try:
        await websocket.accept()
        await websocket.send_json({"desktop": True})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        lifecycle.disconnected()


async def verify_local_app_token(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        token = request.headers.get("X-App-Token") or request.cookies.get("app_token")
        if not token or not hmac.compare_digest(token, request.app.state.session_token):
            return JSONResponse(
                status_code=403,
                content={"success": False, "detail": "Forbidden: Invalid application token"},
            )
    return await call_next(request)


async def get_favicon():
    fav = STATIC_DIR / "favicon.ico"
    if fav.exists():
        return FileResponse(fav)
    return HTMLResponse("", status_code=404)


def serve_index(request: Request):
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Web UI static files not found</h1>", status_code=404)
    content = index_file.read_text(encoding="utf-8")
    token = request.app.state.session_token
    token_tag = f'<script>window.__APP_TOKEN__ = "{token}";</script>'
    if getattr(request.app.state, "desktop_lifecycle", None) is not None:
        token_tag += '<script src="/static/desktop-session.js"></script>'
    if "<head>" in content:
        content = content.replace("<head>", f"<head>\n  {token_tag}", 1)
    else:
        content = f"{token_tag}\n{content}"
    response = HTMLResponse(content)
    response.set_cookie(key="app_token", value=token, httponly=True, samesite="strict", path="/")
    return response


@asynccontextmanager
async def lifespan(application: FastAPI):
    try:
        yield
    finally:
        await asyncio.to_thread(application.state.runtime.shutdown)


def create_app(*, engine_provider: Optional[EngineProvider] = None) -> FastAPI:
    application = FastAPI(
        title="Apple Music Playlist Importer", version=__version__, lifespan=lifespan,
    )
    runtime = WebRuntime()
    application.state.runtime = runtime
    application.state.engine_provider = engine_provider or runtime.get_shared_engine
    application.state.session_token = secrets.token_urlsafe(32)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://127.0.0.1",
            "http://localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.middleware("http")(verify_local_app_token)
    application.add_api_websocket_route("/api/desktop-session", desktop_window_session)
    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    application.add_api_route("/favicon.ico", get_favicon)
    application.add_api_route("/", serve_index, response_class=HTMLResponse)
    for feature in (auth, ingestion, diagnostics, matching, sync, bilibili, library, local):
        application.include_router(feature.router)
    return application


# Preserve the desktop/CLI entry point and the original module-level integration
# hooks. Resolve the default provider at call time so it remains replaceable.
app = create_app(engine_provider=lambda: get_shared_engine())
SESSION_API_TOKEN = app.state.session_token
get_shared_engine = app.state.runtime.get_shared_engine
invalidate_shared_engine = app.state.runtime.invalidate_shared_engine
_auth_validation_cache = app.state.runtime.auth_cache
_on_auto_token_saved = app.state.runtime.on_auto_token_saved
