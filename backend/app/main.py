import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import get_settings
from .db import init_db
from .routers import auth, dyndns, projects, provisioner, records, shared_zones

log = logging.getLogger("dns-manager")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    s = get_settings()
    if not s.bearer_enabled:
        log.warning("OIDC is not configured (OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET): nobody can sign in.")
    elif not s.allowed_client_id_set:
        log.warning("OIDC_ALLOWED_CLIENT_IDS is empty: access tokens of every client of the provider are accepted.")
    if not s.provisioner_secret:
        log.warning("PROVISIONER_SECRET is not set: orders of the portal cannot be provisioned.")
    if not s.portal_api_url:
        log.warning("PORTAL_API_URL is not set: projects cannot be read, so nobody can use any zone.")
    yield


def create_app() -> FastAPI:
    # Operation ids are the handler names, so that generated clients get readable method names.
    app = FastAPI(
        title="DNS Manager",
        version="0.3.0",
        lifespan=lifespan,
        generate_unique_id_function=lambda route: route.name,
    )
    for module in (auth, projects, shared_zones, records, dyndns, provisioner):
        app.include_router(module.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    return app


app = create_app()
