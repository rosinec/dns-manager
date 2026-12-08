"""Client of the my.e-infra.cz portal API, which owns projects and their teams.

Called with the signed-in user's own access token, so the portal answers with exactly what that
user may see: ``GET /me/projects/`` lists their personal project and the projects of their teams
together with their role in each. Answers are cached briefly under a hash of the token.

Administrators also look at projects they are not on the team of: ``GET /projects/{id}/``, which
the portal answers for tokens carrying its administrator scope.
"""

import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass
from typing import Literal

import httpx

from .cache import TTLCache
from .config import get_settings
from .tokens import token_hash

log = logging.getLogger(__name__)

# Replaced in tests.
http = httpx.Client(timeout=5)
_cache = TTLCache()

# Portal role -> role here. Owners act (and approve); members request.
ROLES: dict[str, Literal["manager", "member"]] = {"owner": "manager", "member": "member"}


class PortalUnavailable(Exception):
    """The portal could not be asked or did not answer as expected."""


class PortalRefused(Exception):
    """The portal did not accept the user's token (401) or has no account for it (403)."""

    def __init__(self, status: int):
        super().__init__(f"The portal answered HTTP {status}")
        self.status = status


@dataclass(frozen=True)
class PortalProject:
    id: int
    name: str
    description: str
    role: Literal["manager", "member"]
    personal: bool
    team_name: str | None
    # Read-only in the portal from its expiration on.
    expired: bool
    # False for a project that has zones here but that the portal did not return to an
    # administrator: deleted there, or the administrator's token may not read it.
    in_portal: bool = True


def clear_cache() -> None:
    _cache.clear()


def _get(path: str, token: str) -> httpx.Response:
    s = get_settings()
    if not s.portal_api_url:
        raise PortalUnavailable("PORTAL_API_URL is not configured")
    try:
        return http.get(
            s.portal_api_url.rstrip("/") + path,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
    except httpx.HTTPError as e:
        raise PortalUnavailable(f"The portal is not reachable: {e}") from e


def my_projects(token: str, fresh: bool = False) -> list[PortalProject]:
    """The projects of the user the token belongs to, with their role in each.

    ``fresh``: ask the portal even when a recent answer is cached.
    """
    key = "mine:" + token_hash(token)
    cached = None if fresh else _cache.get(key)
    if cached is not None:
        return cached

    r = _get("/me/projects/", token)
    if r.status_code in (401, 403):
        raise PortalRefused(r.status_code)
    if r.status_code != 200:
        raise PortalUnavailable(f"The portal answered HTTP {r.status_code}")
    try:
        rows = r.json()["data"]
        projects = [
            PortalProject(
                id=int(row["id"]),
                name=str(row["name"]),
                description=str(row.get("description") or ""),
                role=ROLES[row["role"]],
                personal=bool(row.get("personal")),
                team_name=row.get("team_name"),
                expired=bool(row.get("expired")),
            )
            for row in rows
            # An unknown role grants nothing.
            if row.get("role") in ROLES
        ]
    except (ValueError, KeyError, TypeError) as e:
        raise PortalUnavailable(f"Unexpected answer from the portal: {e!r}") from e

    _cache.set(key, projects, get_settings().portal_cache_seconds)
    return projects


def my_project(token: str, project_id: int) -> PortalProject | None:
    """One of the user's projects, or None when it is not theirs.

    A project missing from the cached list may have been created a moment ago (the portal's
    order wizard sends users here right after creating one), so the portal is asked once more
    before saying no; that the project is still missing is then remembered like the list is.
    """
    for project in my_projects(token):
        if project.id == project_id:
            return project
    missing = f"missing:{token_hash(token)}:{project_id}"
    if _cache.get(missing):
        return None
    for project in my_projects(token, fresh=True):
        if project.id == project_id:
            return project
    _cache.set(missing, True, get_settings().portal_cache_seconds)
    return None


def project_for_admin(token: str, project_id: int) -> PortalProject | None:
    """A project an administrator is not on the team of; None when the portal does not return it.

    Only call this for administrators: the answer is cached for all of them together.
    """
    key = f"project:{project_id}"
    cached = _cache.get(key)
    if cached is not None:
        return cached[0]

    r = _get(f"/projects/{project_id}/", token)
    if r.status_code == 401:
        raise PortalRefused(401)
    if r.status_code in (403, 404):
        project = None
    elif r.status_code != 200:
        raise PortalUnavailable(f"The portal answered HTTP {r.status_code}")
    else:
        try:
            row = r.json()["data"]
            project = PortalProject(
                id=int(row["id"]),
                name=str(row["name"]),
                description=str(row.get("description") or ""),
                role="manager",
                personal=row.get("owner") is not None,
                team_name=None,
                expired=bool(row.get("expired")),
            )
        except (ValueError, KeyError, TypeError) as e:
            raise PortalUnavailable(f"Unexpected answer from the portal: {e!r}") from e
    _cache.set(key, (project,), get_settings().portal_admin_cache_seconds)
    return project


def sign(timestamp: str, body: str, secret: str) -> str:
    """The portal's signature scheme for provisioners: HMAC-SHA256 (hex) over ``<timestamp>.<body>``."""
    return hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()


def report_driver_event(instance_id: int, event: dict) -> None:
    """Tell the portal how a command for one of its service instances ended.

    ``POST /service-instances/{id}/driver-events/``, signed like the command was. Raises
    PortalUnavailable when the portal did not take it; the portal then sends the command again.
    """
    s = get_settings()
    if not s.portal_api_url:
        raise PortalUnavailable("PORTAL_API_URL is not configured")
    body = json.dumps(event, separators=(",", ":"), sort_keys=True)
    timestamp = str(int(time.time()))
    try:
        r = http.post(
            f"{s.portal_api_url.rstrip('/')}/service-instances/{instance_id}/driver-events/",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Einfra-Signature": f"t={timestamp},v1={sign(timestamp, body, s.provisioner_secret)}",
            },
        )
    except httpx.HTTPError as e:
        raise PortalUnavailable(f"The portal is not reachable: {e}") from e
    if r.status_code >= 300:
        raise PortalUnavailable(f"The portal answered HTTP {r.status_code} to {event.get('event')}")
