"""Zones asked for in the portal's order wizard and held until the order is approved."""

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import get_settings
from .dns.records import slugify
from .models import ZoneRequest, now
from .portal import PortalProject
from .schemas import ZoneRequestOut


def expires_at(request: ZoneRequest) -> datetime:
    return request.created_at + timedelta(days=get_settings().zone_request_days)


def drop_expired(db: Session) -> None:
    """Forget requests whose order was never approved (or never placed). Does not commit."""
    limit = now() - timedelta(days=get_settings().zone_request_days)
    db.execute(delete(ZoneRequest).where(ZoneRequest.created_at < limit))


def held_by_another(db: Session, name: str, project_id: int | None) -> bool:
    """Is the zone name waiting for an order of another project? A project's own request does
    not count: asking again (the wizard was repeated) replaces it."""
    request = db.scalar(select(ZoneRequest).where(ZoneRequest.name == name))
    return request is not None and expires_at(request) > now() and request.project_id != project_id


def request_out(request: ZoneRequest) -> ZoneRequestOut:
    return ZoneRequestOut(
        id=request.id,
        project_id=request.project_id,
        name=request.name,
        shared_zone=request.shared_zone.name if request.shared_zone else None,
        created_at=request.created_at,
        expires_at=expires_at(request),
    )


def project_slug(project: PortalProject) -> str:
    """The sub-zone name proposed for the project: its name as one DNS label."""
    name = project.name
    if project.personal:  # the portal names these "<user> (personal)"
        name = name.removesuffix("(personal)")
    return slugify(name) or f"project-{project.id}"
