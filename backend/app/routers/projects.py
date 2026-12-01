from fastapi import APIRouter, HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import DB, CurrentUser, User, get_project, get_zone
from ..crypto import decrypt_json, encrypt_json
from ..dns import BACKENDS, BackendError
from ..dns.records import RecordError, normalize_zone
from ..models import Change, Project, Zone
from ..schemas import ProjectIn, ProjectOut, ProjectUpdate, ZoneIn, ZoneOut
from ..services import backend_for

router = APIRouter(prefix="/api")


def zone_out(zone: Zone, role: str) -> ZoneOut:
    return ZoneOut(
        id=zone.id,
        project_id=zone.project_id,
        name=zone.name,
        backend=zone.backend,
        default_ttl=zone.default_ttl,
        config=zone.config if role == "manager" else None,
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
        zones=[zone_out(z, role) for z in sorted(project.zones, key=lambda z: z.name)],
        pending_changes=pending or 0,
    )


def require_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(403, "Only administrators can do this")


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
    require_admin(user)
    if db.scalar(select(Project).where(Project.slug == body.slug)):
        raise HTTPException(409, f"Project '{body.slug}' already exists")
    project = Project(**body.model_dump())
    db.add(project)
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


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, user: CurrentUser, db: DB):
    require_admin(user)
    project, _ = get_project(db, user, project_id, manager=True)
    db.delete(project)
    db.commit()


# -- zones -------------------------------------------------------------------------------------


def _validated(body: ZoneIn, existing_secrets: dict | None = None) -> tuple[str, dict, dict]:
    cls = BACKENDS.get(body.backend)
    if cls is None:
        raise HTTPException(422, f"Unknown backend '{body.backend}'")
    secrets = {k: v for k, v in body.secrets.items() if v not in ("", None)}
    if existing_secrets:
        secrets = {**existing_secrets, **secrets}
    try:
        name = normalize_zone(body.name)
        config = cls.Config(**body.config).model_dump()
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
    project, role = get_project(db, user, project_id, manager=True)
    name, config, secrets = _validated(body)
    if db.scalar(select(Zone).where(Zone.name == name)):
        raise HTTPException(409, f"Zone {name} is already managed by a project")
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


@router.put("/zones/{zone_id}", response_model=ZoneOut)
def update_zone(zone_id: int, body: ZoneIn, user: CurrentUser, db: DB):
    zone, role = get_zone(db, user, zone_id, manager=True)
    keep = decrypt_json(zone.secrets_encrypted) if body.backend == zone.backend else None
    name, config, secrets = _validated(body, keep)
    if name != zone.name:
        raise HTTPException(422, "A zone cannot be renamed; remove it and add a new one")
    zone.backend, zone.default_ttl, zone.config = body.backend, body.default_ttl, config
    zone.secrets_encrypted = encrypt_json(secrets)
    db.commit()
    return zone_out(zone, role)


@router.delete("/zones/{zone_id}", status_code=204)
def delete_zone(zone_id: int, user: CurrentUser, db: DB):
    """Stops managing the zone here. Records on the name server are left untouched."""
    zone, _ = get_zone(db, user, zone_id, manager=True)
    db.delete(zone)
    db.commit()


@router.post("/zones/{zone_id}/check")
def check_zone(zone_id: int, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id, manager=True)
    try:
        backend_for(zone).check()
    except BackendError as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": True, "detail": "The name server accepted the credentials"}
