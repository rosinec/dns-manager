"""Who is calling and what they may do.

Callers sign in with an access token of the identity provider, sent by the my.e-infra.cz portal
for its signed-in user. Projects and their teams live in the portal: a user's role in a project
is asked there with that same token (portal owner -> manager, portal member -> member).
"""

import logging
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import portal, tokens
from .config import get_settings
from .db import get_db
from .models import SharedZone, Zone
from .portal import PortalProject

log = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False, description="Access token of the identity provider")


@dataclass
class User:
    sub: str
    name: str
    email: str
    entitlements: list[str]
    # The scopes of the access token, and the token itself for calls to the portal on the user's
    # behalf. The token is never stored or logged.
    scopes: list[str] = field(default_factory=list)
    token: str = field(default="", repr=False)

    @property
    def is_admin(self) -> bool:
        s = get_settings()
        return (
            bool(s.admin_entitlement and s.admin_entitlement in self.entitlements)
            or bool(s.portal_admin_scope and s.portal_admin_scope in self.scopes)
            or self.sub in s.admin_sub_set
        )

    def can_use(self, shared: SharedZone) -> bool:
        """May this user create a sub-zone in the shared zone (in a project they manage)?"""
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


def current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> User:
    if credentials is None:
        raise HTTPException(401, "Not signed in", headers={"WWW-Authenticate": "Bearer"})
    token = credentials.credentials.strip()
    try:
        verified = tokens.verify(token)
    except tokens.TokenCheckUnavailable as e:
        log.error("Access token could not be checked: %s", e)
        raise HTTPException(503, "The identity provider could not be asked; try again") from e
    if verified is None:
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    user = user_from_claims(verified.claims)
    user.scopes = list(verified.scopes)
    user.token = token
    return user


CurrentUser = Annotated[User, Depends(current_user)]
DB = Annotated[Session, Depends(get_db)]


def _ask_portal(call, *args):
    try:
        return call(*args)
    except portal.PortalRefused as e:
        if e.status == 401:
            raise HTTPException(401, "The portal did not accept the access token") from e
        raise HTTPException(403, "You have no account in the portal") from e
    except portal.PortalUnavailable as e:
        log.error("The portal could not be asked: %s", e)
        raise HTTPException(502, "The portal could not be asked for your projects; try again") from e


def my_projects(user: User) -> dict[int, PortalProject]:
    """The user's own projects in the portal, by id."""
    return {p.id: p for p in _ask_portal(portal.my_projects, user.token)}


def unknown_project(project_id: int) -> PortalProject:
    """Stands in for a project that has zones here but that the portal does not return."""
    return PortalProject(
        id=project_id,
        name=f"Project {project_id}",
        description="",
        role="manager",
        personal=False,
        team_name=None,
        expired=False,
        in_portal=False,
    )


def project_for_admin(db: Session, user: User, project_id: int) -> PortalProject | None:
    """Any project, for an administrator: also one whose portal project is gone but whose zones remain."""
    project = _ask_portal(portal.project_for_admin, user.token, project_id)
    if project is None and db.scalar(select(Zone.id).where(Zone.project_id == project_id).limit(1)):
        return unknown_project(project_id)
    return project


def get_project(
    db: Session, user: User, project_id: int, manager: bool = False, write: bool = False
) -> tuple[PortalProject, str]:
    """The project and the caller's role in it.

    ``manager``: only managers may do this. ``write``: this changes something, which an expired
    project (read-only in the portal) does not allow. Administrators are managers everywhere.
    """
    project = _ask_portal(portal.my_project, user.token, project_id)
    if project is None and user.is_admin:
        project = project_for_admin(db, user, project_id)
    if project is None:
        # Same answer for "does not exist" and "not yours": do not reveal other projects.
        raise HTTPException(404, "Project not found")
    role = "manager" if user.is_admin else project.role
    if manager and role != "manager":
        raise HTTPException(403, "Only project managers can do this")
    if write and project.expired and not user.is_admin:
        raise HTTPException(409, "The project has expired in the portal and is read-only until it is extended")
    return project, role


def get_zone(db: Session, user: User, zone_id: int, manager: bool = False, write: bool = False) -> tuple[Zone, str]:
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise HTTPException(404, "Zone not found")
    try:
        _, role = get_project(db, user, zone.project_id, manager, write)
    except HTTPException as e:
        if e.status_code == 404:
            raise HTTPException(404, "Zone not found") from e
        raise
    return zone, role
