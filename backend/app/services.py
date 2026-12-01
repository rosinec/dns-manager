"""Operations shared by the API, the approval flow and the DynDNS endpoint."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import decrypt_json
from .dns import BACKENDS, BackendError, DNSBackend, RRSet
from .models import Change, TrackedRecord, Zone, now


def backend_for(zone: Zone) -> DNSBackend:
    return BACKENDS[zone.backend](zone.name, zone.config, decrypt_json(zone.secrets_encrypted))


def snapshot(zone: Zone, name: str, rtype: str) -> dict | None:
    """Current state of an RRset, for showing reviewers what a change replaces. Best effort."""
    try:
        rrset = backend_for(zone).get_rrset(name, rtype)
    except BackendError:
        return None
    return {"ttl": rrset.ttl, "values": rrset.values} if rrset else None


def _track(db: Session, zone: Zone, action: str, rrset: RRSet) -> None:
    row = db.scalar(
        select(TrackedRecord).where(
            TrackedRecord.zone_id == zone.id, TrackedRecord.name == rrset.name, TrackedRecord.rtype == rrset.rtype
        )
    )
    if action == "delete":
        if row:
            db.delete(row)
    elif row:
        row.ttl, row.values = rrset.ttl, rrset.values
    else:
        db.add(TrackedRecord(zone_id=zone.id, name=rrset.name, rtype=rrset.rtype, ttl=rrset.ttl, values=rrset.values))


def apply_change(db: Session, change: Change, reviewer_sub: str, reviewer_name: str, upsert: bool = False) -> None:
    """Send the change to the DNS backend. Sets status applied; raises BackendError on failure."""
    zone = change.zone
    rrset = RRSet(change.name, change.rtype, change.ttl or 0, list(change.values))
    action = "upsert" if upsert else change.action
    backend_for(zone).apply(action, rrset)
    _track(db, zone, change.action, rrset)
    change.status = "applied"
    change.error = ""
    change.reviewer_sub, change.reviewer_name = reviewer_sub, reviewer_name
    change.reviewed_at = now()
