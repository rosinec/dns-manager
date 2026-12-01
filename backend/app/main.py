import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from .config import get_settings
from .db import init_db
from .routers import auth, dyndns, projects, records, shared_zones

log = logging.getLogger("dns-manager")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    s = get_settings()
    if s.dev_auth_enabled:
        log.warning("DEV_AUTH_ENABLED is on: anyone can sign in as anyone. Never use this in production.")
    if not s.oidc_enabled and not s.dev_auth_enabled:
        log.warning("OIDC is not configured (OIDC_ISSUER, OIDC_CLIENT_ID): nobody can sign in.")
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="DNS Manager", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware,
        secret_key=s.secret_key,
        session_cookie="dnsm_session",
        max_age=s.session_hours * 3600,
        same_site="lax",
        https_only=s.cookie_secure,
    )
    for module in (auth, projects, shared_zones, records, dyndns):
        app.include_router(module.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    if s.static_dir:
        static = Path(s.static_dir)
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "auth/", "nic/")):
                raise HTTPException(404, "Not found")
            candidate = (static / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(static.resolve()):
                return FileResponse(candidate)
            return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
