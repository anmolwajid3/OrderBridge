"""OrderBridge web application entry point.

Run:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .auth import LoginRequired, hash_password
from .config import config
from .db import SessionLocal, User, Workspace, init_db
from .pipeline import run
from .settings_store import has_settings, load_settings_file, save_settings
from .web import routes_admin, routes_auth, routes_orders
from .web.common import render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("orderbridge")


def bootstrap() -> None:
    """Create tables, the default workspace, an optional first admin and settings."""
    init_db()
    with SessionLocal() as db:
        ws = db.query(Workspace).first()
        if ws is None:
            ws = Workspace(name=config.app_name)
            db.add(ws)
            db.commit()
        if db.query(User).first() is None and config.admin_username and config.admin_password:
            db.add(User(workspace_id=ws.id, username=config.admin_username,
                        password_hash=hash_password(config.admin_password), is_admin=True))
            db.commit()
            log.info("Created admin user '%s' from .env", config.admin_username)
        if config.initial_settings_file and not has_settings(db, ws.id):
            path = Path(config.initial_settings_file)
            if not path.is_absolute():
                path = config.base_dir / path
            if path.is_file():
                save_settings(db, ws.id, load_settings_file(path))
                log.info("Loaded initial settings from %s", path)
            else:
                log.warning("INITIAL_SETTINGS_FILE %s not found", path)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bootstrap()
    run.requeue_unfinished()
    run.start_retention_thread()
    yield


app = FastAPI(title=config.app_name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.secret_key,
    session_cookie="orderbridge_session",
    max_age=60 * 60 * 12,
    same_site="lax",
    https_only=config.https_only_cookies,
)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.include_router(routes_auth.router)
app.include_router(routes_orders.router)
app.include_router(routes_admin.router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _exc: LoginRequired):
    if request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"detail": "login required"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(HTTPException)
async def _http_error(request: Request, exc: HTTPException):
    if request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return render(request, "error.html", status_code=exc.status_code, code=exc.status_code, detail=exc.detail)


@app.get("/health")
def health():
    return {"status": "ok"}
