import logging

from authlib.integrations.base_client import OAuthError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from sqlalchemy import select

from ..auth import DB, CurrentUser, User, end_session, oauth, start_session, user_from_claims
from ..models import SharedZone
from ..config import get_settings
from ..schemas import UserOut

log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/config")
def public_config():
    s = get_settings()
    return {"oidc_enabled": s.oidc_enabled, "dev_auth_enabled": s.dev_auth_enabled}


@router.get("/api/me", response_model=UserOut)
def me(user: CurrentUser, db: DB):
    can_create = user.is_admin or any(user.can_use(z) for z in db.scalars(select(SharedZone)))
    return UserOut(
        sub=user.sub, name=user.name, email=user.email, is_admin=user.is_admin, can_create_projects=can_create
    )


@router.get("/auth/login")
async def login(request: Request):
    if not get_settings().oidc_enabled:
        raise HTTPException(404, "OIDC is not configured")
    redirect_uri = get_settings().base_url.rstrip("/") + "/auth/callback"
    return await oauth.oidc.authorize_redirect(request, redirect_uri)


@router.get("/auth/callback")
async def callback(request: Request, db: DB):
    if not get_settings().oidc_enabled:
        raise HTTPException(404, "OIDC is not configured")
    try:
        token = await oauth.oidc.authorize_access_token(request)
        claims = dict(token.get("userinfo") or {})
        # Entitlements are usually released by the userinfo endpoint rather than in the ID token.
        claims.update(await oauth.oidc.userinfo(token=token))
    except OAuthError as e:
        log.warning("OIDC login failed: %s", e)
        return RedirectResponse("/login?error=1")
    if "sub" not in claims:
        return RedirectResponse("/login?error=1")
    start_session(request, db, user_from_claims(claims))
    return RedirectResponse("/")


class DevLogin(BaseModel):
    sub: str
    name: str = ""
    email: str = ""
    entitlements: list[str] = []


@router.post("/auth/dev-login", status_code=204)
def dev_login(body: DevLogin, request: Request, db: DB):
    if not get_settings().dev_auth_enabled:
        raise HTTPException(404, "Not found")
    start_session(request, db, User(body.sub, body.name or body.sub, body.email, body.entitlements))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: DB):
    end_session(request, db)
