import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from authlib.integrations.starlette_client import OAuth
from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Project, SharedZone, UserSession, Zone, now

CSRF_HEADER = "x-requested-with"

oauth = OAuth()
_settings = get_settings()
if _settings.oidc_enabled:
    oauth.register(
        "oidc",
        client_id=_settings.oidc_client_id,
        client_secret=_settings.oidc_client_secret or None,
        server_metadata_url=_settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs={"scope": _settings.oidc_scopes, "code_challenge_method": "S256"},
    )


@dataclass
class User:
    sub: str
    name: str
    email: str
    entitlements: list[str]

    @property
    def is_admin(self) -> bool:
        s = get_settings()
        return bool(s.admin_entitlement and s.admin_entitlement in self.entitlements) or self.sub in s.admin_sub_set

    def role_in(self, project: Project) -> str | None:
        if self.is_admin or self.sub in (project.manager_subs or []):
            return "manager"
        if project.manager_entitlement and project.manager_entitlement in self.entitlements:
            return "manager"
        if project.member_entitlement and project.member_entitlement in self.entitlements:
            return "member"
        return None


    def can_use(self, shared: SharedZone) -> bool:
        """May this user create a sub-zone in the shared zone?"""
        return self.is_admin or shared.open_to_all or bool(set(shared.allowed_entitlements or []) & set(self.entitlements))


def user_from_claims(claims: dict) -> User:
    raw = claims.get(get_settings().oidc_entitlement_claim) or []
    if isinstance(raw, str):
        raw = [raw]
    sub = str(claims["sub"])
    return User(
        sub=sub,
        name=claims.get("name") or claims.get("preferred_username") or sub,
        email=claims.get("email") or "",
        entitlements=[str(e) for e in raw],
    )


def _hash(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


def start_session(request: Request, db: Session, user: User) -> None:
    db.execute(delete(UserSession).where(UserSession.expires_at < now()))
    sid = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            id_hash=_hash(sid),
            user=user.__dict__,
            expires_at=now() + timedelta(hours=get_settings().session_hours),
        )
    )
    db.commit()
    request.session.clear()
    request.session["sid"] = sid


def end_session(request: Request, db: Session) -> None:
    sid = request.session.pop("sid", None)
    if sid:
        db.execute(delete(UserSession).where(UserSession.id_hash == _hash(sid)))
        db.commit()


def current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User:
    sid = request.session.get("sid")
    row = db.get(UserSession, _hash(sid)) if sid else None
    if row is None or row.expires_at < now():
        raise HTTPException(401, "Not signed in")
    # The session cookie is SameSite=Lax; additionally require a header that a cross-site
    # form or simple request cannot set, so state changes cannot be forged from other origins.
    if request.method not in ("GET", "HEAD", "OPTIONS") and CSRF_HEADER not in request.headers:
        raise HTTPException(403, "Missing X-Requested-With header")
    return User(**row.user)


CurrentUser = Annotated[User, Depends(current_user)]
DB = Annotated[Session, Depends(get_db)]


def get_project(db: Session, user: User, project_id: int, manager: bool = False) -> tuple[Project, str]:
    project = db.get(Project, project_id)
    role = user.role_in(project) if project else None
    if role is None:
        # Same answer for "does not exist" and "not yours": do not reveal other projects.
        raise HTTPException(404, "Project not found")
    if manager and role != "manager":
        raise HTTPException(403, "Only project managers can do this")
    return project, role


def get_zone(db: Session, user: User, zone_id: int, manager: bool = False) -> tuple[Zone, str]:
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(404, "Zone not found")
    try:
        _, role = get_project(db, user, zone.project_id, manager)
    except HTTPException as e:
        if e.status_code == 404:
            raise HTTPException(404, "Zone not found") from e
        raise
    return zone, role
