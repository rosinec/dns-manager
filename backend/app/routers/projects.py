from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import DB, CurrentUser, User, get_project, get_zone, my_projects, project_for_admin
from ..crypto import decrypt_json, encrypt_json
from ..dns import BACKENDS, BackendError
from ..dns.records import RecordError, normalize_zone
from ..models import Change, SharedZone, Zone
from ..portal import PortalProject
from ..schemas import CheckResult, ProjectOut, SubzoneIn, ZoneIn, ZoneOut, ZoneRemoved
from ..services import backend_for, purge_subzone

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
    )


def project_out(db: Session, project: PortalProject, role: str, zones: list[Zone] | None = None) -> ProjectOut:
    if zones is None:
        zones = list(db.scalars(select(Zone).where(Zone.project_id == project.id)))
    pending = db.scalar(
        select(func.count(Change.id)).join(Zone).where(Zone.project_id == project.id, Change.status == "pending")
    )
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        role=role,
        personal=project.personal,
        team_name=project.team_name,
        expired=project.expired,
        in_portal=project.in_portal,
        zones=[zone_out(z, role) for z in sorted(zones, key=lambda z: z.name)],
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
    if db.scalar(select(Zone).where(Zone.name == name)):
        raise HTTPException(409, f"Zone {name} is already managed by a project")
    for shared in db.scalars(select(SharedZone)):
        if name == shared.name or name.endswith("." + shared.name):
            raise HTTPException(409, f"{name} belongs to the shared zone {shared.name}; add it as a sub-zone")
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
    from .shared_zones import create_subzone

    project, role = get_project(db, user, project_id, manager=True, write=True)
    if not project.in_portal:
        raise HTTPException(404, "Project not found")
    zone = create_subzone(db, user, project.id, body)
    db.commit()
    return zone_out(zone, role)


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
