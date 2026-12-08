from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..auth import DB, CurrentUser, get_project, get_zone
from ..dns import BackendError, ListingUnavailable, RRSet
from ..dns.records import RecordError, validate
from ..models import Change, TrackedRecord, Zone, now
from ..schemas import ChangeIn, ChangeOut, RecordList, RecordOut, ReviewIn
from ..services import apply_change, backend_for, snapshot

router = APIRouter(prefix="/api")


def change_out(change: Change) -> ChangeOut:
    return ChangeOut.model_validate(
        {
            **{k: getattr(change, k) for k in ChangeOut.model_fields if k not in ("zone_name", "type")},
            "zone_name": change.zone.name,
            "type": change.rtype,
        }
    )


def _record_out(zone: Zone, r: RRSet | TrackedRecord) -> RecordOut:
    return RecordOut(
        name=r.name,
        fqdn=zone.name if r.name == "@" else f"{r.name}.{zone.name}",
        type=r.rtype,
        ttl=r.ttl,
        values=r.values,
        protected=r.name == "@" and r.rtype == "NS" and zone.shared_zone_id is None,
    )


@router.get("/zones/{zone_id}/records", response_model=RecordList)
def list_records(zone_id: int, user: CurrentUser, db: DB):
    zone, _ = get_zone(db, user, zone_id)
    try:
        rrsets, source, warning = backend_for(zone).list_records(), "server", ""
    except ListingUnavailable as e:
        rrsets = db.scalars(select(TrackedRecord).where(TrackedRecord.zone_id == zone.id)).all()
        source = "tracked"
        warning = f"The zone could not be read from the name server ({e}). Showing only records written through this service."
    out = [_record_out(zone, r) for r in rrsets]
    out.sort(key=lambda r: (r.name != "@", r.name.split(".")[::-1], r.type))
    return RecordList(source=source, warning=warning, records=out)


@router.post("/zones/{zone_id}/changes", response_model=ChangeOut, status_code=201)
def submit_change(zone_id: int, body: ChangeIn, user: CurrentUser, db: DB):
    """Managers' changes are applied immediately; members' changes wait for a manager's approval."""
    zone, role = get_zone(db, user, zone_id, write=True)
    try:
        name, rtype, ttl, values = validate(
            zone.name,
            body.action,
            body.name,
            body.type,
            body.ttl,
            body.values,
            zone.default_ttl,
            subzone=zone.shared_zone_id is not None,
        )
    except RecordError as e:
        raise HTTPException(422, str(e)) from e

    change = Change(
        zone=zone,
        action=body.action,
        name=name,
        rtype=rtype,
        ttl=ttl,
        values=values,
        previous=snapshot(zone, name, rtype) if body.action != "create" else None,
        status="pending",
        comment=body.comment,
        requester_sub=user.sub,
        requester_name=user.name,
    )
    db.add(change)
    if role == "manager":
        try:
            apply_change(db, change, user.sub, user.name)
        except BackendError as e:
            db.rollback()
            raise HTTPException(502, str(e)) from e
    db.commit()
    return change_out(change)


@router.get("/projects/{project_id}/changes", response_model=list[ChangeOut])
def list_changes(
    project_id: int,
    user: CurrentUser,
    db: DB,
    status: Literal["pending", "applied", "rejected", "failed", "cancelled"] | None = None,
    limit: int = 200,
):
    get_project(db, user, project_id)
    query = select(Change).join(Zone).where(Zone.project_id == project_id)
    if status:
        query = query.where(Change.status == status)
    query = query.order_by(Change.created_at.desc(), Change.id.desc()).limit(min(max(limit, 1), 1000))
    return [change_out(c) for c in db.scalars(query)]


def _reviewable(db, user, change_id: int) -> Change:
    change = db.get(Change, change_id)
    if change is None:
        raise HTTPException(404, "Change not found")
    get_zone(db, user, change.zone_id, manager=True, write=True)
    if change.status not in ("pending", "failed"):
        raise HTTPException(409, f"This request is already {change.status}")
    return change


@router.post("/changes/{change_id}/approve", response_model=ChangeOut)
def approve_change(change_id: int, body: ReviewIn, user: CurrentUser, db: DB):
    """Approve and apply. If the name server rejects it, the request becomes 'failed' and can be retried."""
    change = _reviewable(db, user, change_id)
    change.review_comment = body.comment
    try:
        apply_change(db, change, user.sub, user.name)
    except BackendError as e:
        change.status, change.error = "failed", str(e)
        change.reviewer_sub, change.reviewer_name, change.reviewed_at = user.sub, user.name, now()
    db.commit()
    return change_out(change)


@router.post("/changes/{change_id}/reject", response_model=ChangeOut)
def reject_change(change_id: int, body: ReviewIn, user: CurrentUser, db: DB):
    change = _reviewable(db, user, change_id)
    change.status, change.review_comment = "rejected", body.comment
    change.reviewer_sub, change.reviewer_name, change.reviewed_at = user.sub, user.name, now()
    db.commit()
    return change_out(change)


@router.post("/changes/{change_id}/cancel", response_model=ChangeOut)
def cancel_change(change_id: int, user: CurrentUser, db: DB):
    change = db.get(Change, change_id)
    if change is None:
        raise HTTPException(404, "Change not found")
    get_zone(db, user, change.zone_id, write=True)
    if change.requester_sub != user.sub:
        raise HTTPException(403, "Only the requester can cancel a request")
    if change.status != "pending":
        raise HTTPException(409, f"This request is already {change.status}")
    change.status = "cancelled"
    db.commit()
    return change_out(change)
