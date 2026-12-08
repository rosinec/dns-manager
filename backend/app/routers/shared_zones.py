"""Shared zones: preconfigured by administrators, used by projects through sub-zones."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import DB, CurrentUser, User
from ..crypto import decrypt_json, encrypt_json
from ..dns import BackendError, ListingUnavailable
from ..dns.records import RecordError, normalize_subzone
from ..models import SharedZone, Zone
from ..schemas import Availability, CheckResult, SharedZoneAdminOut, SharedZoneIn, SharedZoneOut, SubzoneIn
from ..services import ScopedBackend, shared_backend
from ..zone_requests import held_by_another
from .projects import require_admin, validated_backend

router = APIRouter(prefix="/api")


def _admin_out(z: SharedZone) -> SharedZoneAdminOut:
    return SharedZoneAdminOut(
        id=z.id,
        name=z.name,
        default_ttl=z.default_ttl,
        backend=z.backend,
        config=z.config,
        allowed_entitlements=z.allowed_entitlements,
        open_to_all=z.open_to_all,
        reserved=z.reserved,
        subzones=len(z.subzones),
    )


def _clean(body: SharedZoneIn) -> dict:
    try:
        reserved = sorted({normalize_subzone(r) for r in body.reserved if r.strip()})
    except RecordError as e:
        raise HTTPException(422, f"Reserved names: {e}") from e
    return {
        "allowed_entitlements": sorted({e.strip() for e in body.allowed_entitlements if e.strip()}),
        "open_to_all": body.open_to_all,
        "reserved": reserved,
        "default_ttl": body.default_ttl,
    }


def usable_shared_zone(db: Session, user: User, shared_zone_id: int) -> SharedZone:
    shared = db.get(SharedZone, shared_zone_id)
    if shared is None or not user.can_use(shared):
        # Same answer for "does not exist" and "not for you".
        raise HTTPException(404, "Shared zone not found")
    return shared


def check_subzone(db: Session, shared: SharedZone, name: str, project_id: int | None = None) -> tuple[str, str]:
    """Return (label, problem); problem is empty when the sub-zone can be handed out.

    ``project_id``: the project asking, whose own pending request for the name is not a problem.
    """
    try:
        label = normalize_subzone(name)
    except RecordError as e:
        return name, str(e)
    fqdn = f"{label}.{shared.name}"
    if label in shared.reserved:
        return label, f"{fqdn} is reserved"
    if db.scalar(select(Zone).where(Zone.name == fqdn)):
        return label, f"{fqdn} is already taken"
    if held_by_another(db, fqdn, project_id):
        return label, f"{fqdn} is already requested by another project"
    return label, ""


def free_subzone(db: Session, shared: SharedZone, name: str, project_id: int) -> str:
    """The label, once it is certain the project can have it as a sub-zone; HTTP 409/502 otherwise."""
    label, problem = check_subzone(db, shared, name, project_id)
    if problem:
        raise HTTPException(409, problem)
    # Do not hand out a name that already carries records somebody else put there.
    try:
        if ScopedBackend(shared_backend(shared), label).in_use():
            raise HTTPException(409, f"{label}.{shared.name} already has DNS records; ask an administrator")
    except ListingUnavailable:
        pass  # cannot tell without zone transfer
    except BackendError as e:
        raise HTTPException(502, str(e)) from e
    return label


def new_subzone(shared: SharedZone, label: str, project_id: int) -> Zone:
    return Zone(
        project_id=project_id,
        shared_zone=shared,
        name=f"{label}.{shared.name}",
        backend=shared.backend,
        default_ttl=shared.default_ttl,
    )


def create_subzone(db: Session, user: User, project_id: int, body: SubzoneIn) -> Zone:
    """Validate and add (without committing) a sub-zone of a shared zone to the project."""
    shared = usable_shared_zone(db, user, body.shared_zone_id)
    zone = new_subzone(shared, free_subzone(db, shared, body.name, project_id), project_id)
    db.add(zone)
    return zone


# -- for everyone who may use them -------------------------------------------------------------


@router.get("/shared-zones", response_model=list[SharedZoneOut])
def list_shared_zones(user: CurrentUser, db: DB):
    zones = db.scalars(select(SharedZone).order_by(SharedZone.name))
    return [SharedZoneOut(id=z.id, name=z.name, default_ttl=z.default_ttl) for z in zones if user.can_use(z)]


@router.get("/shared-zones/{shared_zone_id}/availability", response_model=Availability)
def subzone_availability(shared_zone_id: int, name: str, user: CurrentUser, db: DB, project_id: int | None = None):
    """Can the name be asked for? With ``project_id``, as seen by that project: a name it has
    itself requested already is still available to it."""
    shared = usable_shared_zone(db, user, shared_zone_id)
    label, problem = check_subzone(db, shared, name, project_id)
    return Availability(available=not problem, fqdn=f"{label}.{shared.name}", reason=problem)


# -- administration ----------------------------------------------------------------------------


@router.get("/admin/shared-zones", response_model=list[SharedZoneAdminOut])
def list_all_shared_zones(user: CurrentUser, db: DB):
    require_admin(user)
    return [_admin_out(z) for z in db.scalars(select(SharedZone).order_by(SharedZone.name))]


@router.post("/admin/shared-zones", response_model=SharedZoneAdminOut, status_code=201)
def create_shared_zone(body: SharedZoneIn, user: CurrentUser, db: DB):
    require_admin(user)
    name, config, secrets = validated_backend(body.name, body.backend, body.config, body.secrets)
    if db.scalar(select(SharedZone).where(SharedZone.name == name)):
        raise HTTPException(409, f"{name} is already a shared zone")
    clash = db.scalar(select(Zone).where((Zone.name == name) | Zone.name.endswith("." + name)))
    if clash:
        raise HTTPException(409, f"Zone {clash.name} of project {clash.project_id} overlaps with {name}")
    shared = SharedZone(
        name=name, backend=body.backend, config=config, secrets_encrypted=encrypt_json(secrets), **_clean(body)
    )
    db.add(shared)
    db.commit()
    return _admin_out(shared)


@router.put("/admin/shared-zones/{shared_zone_id}", response_model=SharedZoneAdminOut)
def update_shared_zone(shared_zone_id: int, body: SharedZoneIn, user: CurrentUser, db: DB):
    require_admin(user)
    shared = db.get(SharedZone, shared_zone_id)
    if shared is None:
        raise HTTPException(404, "Shared zone not found")
    keep = decrypt_json(shared.secrets_encrypted) if body.backend == shared.backend else None
    name, config, secrets = validated_backend(body.name, body.backend, body.config, body.secrets, keep)
    if name != shared.name:
        raise HTTPException(422, "A shared zone cannot be renamed")
    shared.backend, shared.config, shared.secrets_encrypted = body.backend, config, encrypt_json(secrets)
    for key, value in _clean(body).items():
        setattr(shared, key, value)
    db.commit()
    return _admin_out(shared)


@router.delete("/admin/shared-zones/{shared_zone_id}", status_code=204)
def delete_shared_zone(shared_zone_id: int, user: CurrentUser, db: DB):
    require_admin(user)
    shared = db.get(SharedZone, shared_zone_id)
    if shared is None:
        raise HTTPException(404, "Shared zone not found")
    if shared.subzones:
        raise HTTPException(409, f"{len(shared.subzones)} project sub-zone(s) still use {shared.name}")
    db.delete(shared)
    db.commit()


@router.post("/admin/shared-zones/{shared_zone_id}/check", response_model=CheckResult)
def check_shared_zone(shared_zone_id: int, user: CurrentUser, db: DB):
    require_admin(user)
    shared = db.get(SharedZone, shared_zone_id)
    if shared is None:
        raise HTTPException(404, "Shared zone not found")
    backend = shared_backend(shared)
    try:
        backend.check()
    except BackendError as e:
        return {"ok": False, "detail": str(e)}
    try:
        backend.list_names()
    except ListingUnavailable:
        return {
            "ok": True,
            "detail": "Updates work, but zone transfer is refused: sub-zones will only list records "
            "created here, and releasing one cannot find records made elsewhere.",
        }
    return {"ok": True, "detail": "The name server accepted the credentials"}
