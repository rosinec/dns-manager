"""Operations shared by the API, the approval flow and the DynDNS endpoint."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .crypto import decrypt_json
from .dns import BACKENDS, BackendError, DNSBackend, ListingUnavailable, RRSet
from .models import Change, SharedZone, TrackedRecord, Zone, now


class ScopedBackend:
    """A sub-zone of a shared zone: the shared zone's backend, confined to one label.

    Record names are relative to the sub-zone on this side and relative to the shared zone
    on the backend's side; nothing outside ``<label>.<shared zone>`` can be read or written.
    """

    def __init__(self, parent: DNSBackend, label: str):
        self.parent, self.label = parent, label

    def _up(self, name: str) -> str:
        return self.label if name == "@" else f"{name}.{self.label}"

    def _down(self, name: str) -> str | None:
        if name == self.label:
            return "@"
        if name.endswith("." + self.label):
            return name[: -len(self.label) - 1]
        return None

    def list_records(self) -> list[RRSet]:
        out = []
        for r in self.parent.list_records():
            name = self._down(r.name)
            if name is not None:
                out.append(RRSet(name, r.rtype, r.ttl, r.values))
        return out

    def get_rrset(self, name: str, rtype: str) -> RRSet | None:
        r = self.parent.get_rrset(self._up(name), rtype)
        return RRSet(name, r.rtype, r.ttl, r.values) if r else None

    def apply(self, action: str, rrset: RRSet) -> None:
        self.parent.apply(action, RRSet(self._up(rrset.name), rrset.rtype, rrset.ttl, rrset.values))

    def check(self) -> None:
        self.parent.check()

    def in_use(self) -> bool:
        """Does the name server already hold records in this sub-zone? Raises ListingUnavailable."""
        return any(self._down(name) is not None for name in self.parent.list_names())

    def purge(self, fallback_names: list[str]) -> tuple[int, bool]:
        """Delete every record in the sub-zone. Returns (names deleted, whether the list was complete).

        Without zone transfer only ``fallback_names`` (records written through this service)
        can be found.
        """
        try:
            names = [n for n in self.parent.list_names() if self._down(n) is not None]
            complete = True
        except ListingUnavailable:
            names = [self._up(n) for n in fallback_names]
            complete = False
        if names:
            self.parent.delete_names(names)
        return len(names), complete


def shared_backend(shared: SharedZone) -> DNSBackend:
    return BACKENDS[shared.backend](shared.name, shared.config, decrypt_json(shared.secrets_encrypted))


def subzone_label(zone: Zone) -> str:
    return zone.name[: -len(zone.shared_zone.name) - 1]


def backend_for(zone: Zone) -> DNSBackend | ScopedBackend:
    if zone.shared_zone is not None:
        return ScopedBackend(shared_backend(zone.shared_zone), subzone_label(zone))
    return BACKENDS[zone.backend](zone.name, zone.config, decrypt_json(zone.secrets_encrypted))


def purge_subzone(db: Session, zone: Zone) -> tuple[int, bool]:
    tracked = db.scalars(select(TrackedRecord.name).where(TrackedRecord.zone_id == zone.id)).all()
    return backend_for(zone).purge(sorted(set(tracked)))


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
