from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import DB, CurrentUser, User, get_project, get_zone, my_projects, project_for_admin
from ..crypto import decrypt_json, encrypt_json
from ..dns import BACKENDS, BackendError
from ..dns.records import RecordError, normalize_zone
from ..models import Change, SharedZone, Zone, ZoneRequest, now
from ..portal import PortalProject
from ..schemas import (
    CheckResult,
    ProjectOut,
    SubzoneIn,
    ZoneIn,
    ZoneOut,
    ZoneRemoved,
    ZoneRequestIn,
    ZoneRequestOut,
)
from ..services import backend_for, purge_subzone
from ..zone_requests import drop_expired, expires_at, held_by_another, project_slug, request_out

router = APIRouter(prefix="/api")


def zone_out(zone: Zone, role: str) -> ZoneOut:
    shared = zone.shared_zone
    return ZoneOut(
        id=zone.id,
        project_id=zone.project_id,
        name=zone.name,
        backend=zone.backend,
        default_ttl=zone.default_ttl,
        # A shared zone's connection details belong to administrators, not to the project.
        config=zone.config if role == "manager" and shared is None else None,
        shared_zone=shared.name if shared else None,
        service_instance=zone.service.instance_id if zone.service else None,
    )


def project_out(db: Session, project: PortalProject, role: str, zones: list[Zone] | None = None) -> ProjectOut:
    if zones is None:
        zones = list(db.scalars(select(Zone).where(Zone.project_id == project.id)))
    pending = db.scalar(
        select(func.count(Change.id)).join(Zone).where(Zone.project_id == project.id, Change.status == "pending")
    )
    requests = db.scalars(select(ZoneRequest).where(ZoneRequest.project_id == project.id).order_by(ZoneRequest.name))
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        role=role,
        personal=project.personal,
        team_name=project.team_name,
        expired=project.expired,
        in_portal=project.in_portal,
        slug=project_slug(project),
        zones=[zone_out(z, role) for z in sorted(zones, key=lambda z: z.name)],
        zone_requests=[request_out(r) for r in requests if expires_at(r) > now()],
        pending_changes=pending or 0,
    )


def require_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(403, "Only administrators can do this")


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(user: CurrentUser, db: DB):
    """The caller's projects in the portal, with their zones here (a project may have none yet).
    Administrators also get every other project that has zones, including those whose portal
    project is gone (``in_portal`` false), so that such zones can be found and released."""
    mine = my_projects(user)
    zones: dict[int, list[Zone]] = {}
    query = select(Zone) if user.is_admin else select(Zone).where(Zone.project_id.in_(mine))
    for zone in db.scalars(query):
        zones.setdefault(zone.project_id, []).append(zone)

    out = [
        project_out(db, p, "manager" if user.is_admin else p.role, zones.get(p.id, []))
        for p in mine.values()
    ]
    for project_id in zones.keys() - mine.keys():  # administrators only
        project = project_for_admin(db, user, project_id)
        out.append(project_out(db, project, "manager", zones[project_id]))
    return sorted(out, key=lambda p: (p.name.lower(), p.id))


@router.get("/projects/{project_id}", response_model=ProjectOut)
def read_project(project_id: int, user: CurrentUser, db: DB):
    project, role = get_project(db, user, project_id)
    return project_out(db, project, role)


def _release(db: Session, zone: Zone, force: bool) -> tuple[int, bool]:
    """Delete a sub-zone's records from the name server before it is handed back."""
    if zone.shared_zone is None:
        return 0, True
    try:
        return purge_subzone(db, zone)
    except BackendError as e:
        if force:
            return 0, False
        raise HTTPException(502, f"Records of {zone.name} could not be deleted from the name server: {e}") from e


# -- zones -------------------------------------------------------------------------------------


def validated_backend(
    zone_name: str, kind: str, config: dict, secrets: dict, existing_secrets: dict | None = None
) -> tuple[str, dict, dict]:
    cls = BACKENDS.get(kind)
    if cls is None:
        raise HTTPException(422, f"Unknown backend '{kind}'")
    secrets = {k: v for k, v in secrets.items() if v not in ("", None)}
    if existing_secrets:
        secrets = {**existing_secrets, **secrets}
    try:
        name = normalize_zone(zone_name)
        config = cls.Config(**config).model_dump()
        secrets = cls.Secrets(**secrets).model_dump()
    except RecordError as e:
        raise HTTPException(422, str(e)) from e
    except ValidationError as e:
        first = e.errors()[0]
        raise HTTPException(422, f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from e
    return name, config, secrets


def check_own_zone(db: Session, name: str, project_id: int) -> None:
    """HTTP 409 unless the project can have ``name`` as a zone with its own credentials."""
    if db.scalar(select(Zone).where(Zone.name == name)):
        raise HTTPException(409, f"Zone {name} is already managed by a project")
    for shared in db.scalars(select(SharedZone)):
        if name == shared.name or name.endswith("." + shared.name):
            raise HTTPException(409, f"{name} belongs to the shared zone {shared.name}; add it as a sub-zone")
    if held_by_another(db, name, project_id):
        raise HTTPException(409, f"Zone {name} is already requested by another project")


@router.get("/backends")
def list_backends(user: CurrentUser):
    """JSON schemas of the available backends, for building configuration forms."""
    return {
        kind: {"config": cls.Config.model_json_schema(), "secrets": cls.Secrets.model_json_schema()}
        for kind, cls in BACKENDS.items()
    }


@router.post("/projects/{project_id}/zones", response_model=ZoneOut, status_code=201)
def create_zone(project_id: int, body: ZoneIn, user: CurrentUser, db: DB):
    """Attach a zone with its own credentials to a project (administrators only; the project's
    managers can then see and edit its configuration)."""
    if not user.is_admin:
        raise HTTPException(403, "Only administrators can attach a zone with its own credentials")
    project, role = get_project(db, user, project_id)
    if not project.in_portal:
        raise HTTPException(404, "Project not found")
    name, config, secrets = validated_backend(body.name, body.backend, body.config, body.secrets)
    check_own_zone(db, name, project.id)
    zone = Zone(
        project_id=project.id,
        name=name,
        backend=body.backend,
        default_ttl=body.default_ttl,
        config=config,
        secrets_encrypted=encrypt_json(secrets),
    )
    db.add(zone)
    db.commit()
    return zone_out(zone, role)


@router.post("/projects/{project_id}/subzones", response_model=ZoneOut, status_code=201)
def add_subzone(project_id: int, body: SubzoneIn, user: CurrentUser, db: DB):
    """Give a project a sub-zone of a shared zone at once (administrators only). Everybody else
    orders one in the portal: see ``request_zone``."""
    from .shared_zones import create_subzone

    if not user.is_admin:
        raise HTTPException(403, "Only administrators can add a sub-zone directly; order it in the portal")
    project, role = get_project(db, user, project_id)
    if not project.in_portal:
        raise HTTPException(404, "Project not found")
    zone = create_subzone(db, user, project.id, body)
    db.commit()
    return zone_out(zone, role)


@router.post("/projects/{project_id}/zone-requests", response_model=ZoneRequestOut, status_code=201)
def request_zone(project_id: int, body: ZoneRequestIn, user: CurrentUser, db: DB):
    """Ask for a zone, to be ordered in the portal: the order wizard calls this first and puts the
    answer's ``id`` and ``name`` into the order as ``request`` and ``zone``. The zone appears once
    the order is approved. Until then the name is held for the project and, for a zone of its
    own, the credentials are kept here encrypted, since an order must not carry them."""
    from .shared_zones import free_subzone, usable_shared_zone

    project, _ = get_project(db, user, project_id, manager=True, write=True)
    if not project.in_portal:
        raise HTTPException(404, "Project not found")
    drop_expired(db)
    request = ZoneRequest(
        id=str(uuid4()), project_id=project.id, requester_sub=user.sub, requester_name=user.name
    )
    if body.shared_zone_id is not None:
        shared = usable_shared_zone(db, user, body.shared_zone_id)
        label = free_subzone(db, shared, body.name, project.id)
        request.name, request.shared_zone_id = f"{label}.{shared.name}", shared.id
        request.backend, request.default_ttl = shared.backend, shared.default_ttl
    else:
        name, config, secrets = validated_backend(body.name, body.backend, body.config, body.secrets)
        check_own_zone(db, name, project.id)
        try:  # better refused now than after somebody approved the order
            BACKENDS[body.backend](name, config, secrets).check()
        except BackendError as e:
            raise HTTPException(422, f"The name server did not accept the credentials: {e}") from e
        request.name, request.backend, request.default_ttl = name, body.backend, body.default_ttl
        request.config, request.secrets_encrypted = config, encrypt_json(secrets)
    # Asking again replaces the project's earlier request for the same name.
    earlier = db.scalar(select(ZoneRequest).where(ZoneRequest.name == request.name))
    if earlier is not None:
        db.delete(earlier)
        db.flush()
    db.add(request)
    db.commit()
    return request_out(request)


@router.delete("/zone-requests/{request_id}", status_code=204)
def withdraw_zone_request(request_id: str, user: CurrentUser, db: DB):
    """Give the name back, e.g. when the order could not be placed. An order already placed for
    the request then fails when it is approved."""
    request = db.get(ZoneRequest, request_id)
    if request is None:
        raise HTTPException(404, "Request not found")
    try:
        get_project(db, user, request.project_id, manager=True)
    except HTTPException as e:
        if e.status_code == 404:
            raise HTTPException(404, "Request not found") from e
        raise
    db.delete(request)
    db.commit()


@router.put("/zones/{zone_id}", response_model=ZoneOut)
def update_zone(zone_id: int, body: ZoneIn, user: CurrentUser, db: DB):
    zone, role = get_zone(db, user, zone_id, manager=True, write=True)
    if zone.shared_zone is not None:
        raise HTTPException(403, "A sub-zone of a shared zone is configured by administrators")
    keep = decrypt_json(zone.secrets_encrypted) if body.backend == zone.backend else None
    name, config, secrets = validated_backend(body.name, body.backend, body.config, body.secrets, keep)
    if name != zone.name:
        raise HTTPException(422, "A zone cannot be renamed; remove it and add a new one")
    zone.backend, zone.default_ttl, zone.config = body.backend, body.default_ttl, config
    zone.secrets_encrypted = encrypt_json(secrets)
    db.commit()
    return zone_out(zone, role)


@router.delete("/zones/{zone_id}", response_model=ZoneRemoved)
def delete_zone(zone_id: int, user: CurrentUser, db: DB, force: bool = False):
    """Stop managing the zone. A custom zone's records are left on its name server. A sub-zone of a
    shared zone is released for others, so its records are deleted first; if that fails the
    sub-zone is kept unless ``force`` is set."""
    zone, _ = get_zone(db, user, zone_id, manager=True)
    if zone.service is not None and not user.is_admin:
        raise HTTPException(409, "This zone is a service of the portal; terminate it there under My services")
    purged, complete = _release(db, zone, force)
    db.delete(zone)
    db.commit()
    return ZoneRemoved(purged_names=purged, purge_complete=complete)


@router.post("/zones/{zone_id}/check", response_model=CheckResult)
def check_zone(zone_id: int, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id, manager=True)
    try:
        backend_for(zone).check()
    except BackendError as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": True, "detail": "The name server accepted the credentials"}
