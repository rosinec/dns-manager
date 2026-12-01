import re
import unicodedata

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import DB, CurrentUser, User, get_project, get_zone
from ..crypto import decrypt_json, encrypt_json
from ..dns import BACKENDS, BackendError
from ..dns.records import RecordError, normalize_zone
from ..models import Change, Project, SharedZone, Zone
from ..schemas import ProjectIn, ProjectOut, ProjectUpdate, SubzoneIn, ZoneIn, ZoneOut, ZoneRemoved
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


def project_out(db: Session, project: Project, role: str) -> ProjectOut:
    manager = role == "manager"
    pending = db.scalar(
        select(func.count(Change.id)).join(Zone).where(Zone.project_id == project.id, Change.status == "pending")
    )
    return ProjectOut(
        id=project.id,
        slug=project.slug,
        name=project.name,
        description=project.description,
        role=role,
        manager_entitlement=project.manager_entitlement if manager else None,
        member_entitlement=project.member_entitlement if manager else None,
        custom_zones=project.custom_zones,
        zones=[zone_out(z, role) for z in sorted(project.zones, key=lambda z: z.name)],
        pending_changes=pending or 0,
    )


def require_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(403, "Only administrators can do this")


def _unique_slug(db: Session, text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:50].strip("-") or "project"
    slug, n = base, 1
    while db.scalar(select(Project).where(Project.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    return slug


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(user: CurrentUser, db: DB):
    out = []
    for project in db.scalars(select(Project).order_by(Project.name)):
        role = user.role_in(project)
        if role:
            out.append(project_out(db, project, role))
    return out


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, user: CurrentUser, db: DB):
    """Anyone allowed in a shared zone can create a project with a sub-zone there and becomes its
    manager. Projects for custom zones (no sub-zone) are created by administrators."""
    from .shared_zones import create_subzone

    if not user.is_admin and (body.subzone is None or body.manager_entitlement or body.member_entitlement):
        raise HTTPException(403, "Only administrators can create projects without a shared zone or set entitlements")
    if body.slug and db.scalar(select(Project).where(Project.slug == body.slug)):
        raise HTTPException(409, f"Project '{body.slug}' already exists")
    project = Project(
        slug=body.slug or _unique_slug(db, body.subzone.name if body.subzone else body.name),
        name=body.name,
        description=body.description,
        manager_entitlement=body.manager_entitlement,
        member_entitlement=body.member_entitlement,
        manager_subs=[user.sub],
        custom_zones=body.subzone is None,
    )
    db.add(project)
    if body.subzone:
        try:
            create_subzone(db, user, project, body.subzone)
        except HTTPException:
            db.rollback()
            raise
    db.commit()
    return project_out(db, project, "manager")


@router.get("/projects/{project_id}", response_model=ProjectOut)
def read_project(project_id: int, user: CurrentUser, db: DB):
    project, role = get_project(db, user, project_id)
    return project_out(db, project, role)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, body: ProjectUpdate, user: CurrentUser, db: DB):
    project, role = get_project(db, user, project_id, manager=True)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    # Who is on the team is decided by administrators, not by the team itself.
    if {"manager_entitlement", "member_entitlement"} & data.keys():
        require_admin(user)
    for key, value in data.items():
        setattr(project, key, value)
    db.commit()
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


@router.delete("/projects/{project_id}", response_model=ZoneRemoved)
def delete_project(project_id: int, user: CurrentUser, db: DB, force: bool = False):
    """Managers can delete a project that only has shared sub-zones (or none); their records are
    removed from the name server. Projects with custom zones are deleted by administrators."""
    project, _ = get_project(db, user, project_id, manager=True)
    if any(z.shared_zone is None for z in project.zones) or project.custom_zones:
        require_admin(user)
    purged, complete = 0, True
    for zone in project.zones:
        n, ok = _release(db, zone, force)
        purged, complete = purged + n, complete and ok
    db.delete(project)
    db.commit()
    return ZoneRemoved(purged_names=purged, purge_complete=complete)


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
    """Attach a zone with its own credentials (administrators, and managers of projects set up for it)."""
    project, role = get_project(db, user, project_id, manager=True)
    if not (user.is_admin or project.custom_zones):
        raise HTTPException(403, "This project can only use shared zones; ask an administrator for a custom zone")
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

    project, role = get_project(db, user, project_id, manager=True)
    zone = create_subzone(db, user, project, body)
    db.commit()
    return zone_out(zone, role)


@router.put("/zones/{zone_id}", response_model=ZoneOut)
def update_zone(zone_id: int, body: ZoneIn, user: CurrentUser, db: DB):
    zone, role = get_zone(db, user, zone_id, manager=True)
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


@router.post("/zones/{zone_id}/check")
def check_zone(zone_id: int, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id, manager=True)
    try:
        backend_for(zone).check()
    except BackendError as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": True, "detail": "The name server accepted the credentials"}
