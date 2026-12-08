from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, TypeDecorator, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetime that stays aware on SQLite (which stores naive values)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class SharedZone(Base):
    """A zone preconfigured by administrators in which projects can get a sub-zone."""

    __tablename__ = "shared_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    backend: Mapped[str] = mapped_column(String(32), default="nsupdate")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    default_ttl: Mapped[int] = mapped_column(default=3600)
    # Who may create sub-zones: holders of any of these entitlements, or every signed-in user.
    allowed_entitlements: Mapped[list] = mapped_column(JSON, default=list)
    open_to_all: Mapped[bool] = mapped_column(default=False)
    # Labels that cannot be taken as a sub-zone.
    reserved: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    subzones: Mapped[list["Zone"]] = relationship(back_populates="shared_zone")
    requests: Mapped[list["ZoneRequest"]] = relationship(back_populates="shared_zone", cascade="all, delete-orphan")


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Id of the project in the my.e-infra.cz portal, which owns projects and their teams.
    project_id: Mapped[int] = mapped_column(index=True)
    # Set for a sub-zone of a shared zone: the name is <label>.<shared zone> and the shared
    # zone's backend and credentials are used; config and secrets below stay empty.
    shared_zone_id: Mapped[int | None] = mapped_column(ForeignKey("shared_zones.id"), default=None)
    # Absolute zone name without the trailing dot, lower case.
    name: Mapped[str] = mapped_column(String(255), unique=True)
    backend: Mapped[str] = mapped_column(String(32), default="nsupdate")
    # Non-secret backend settings; visible to managers.
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # Fernet-encrypted JSON with backend secrets; never returned by the API.
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    default_ttl: Mapped[int] = mapped_column(default=3600)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    shared_zone: Mapped[SharedZone | None] = relationship(back_populates="subzones")
    changes: Mapped[list["Change"]] = relationship(back_populates="zone", cascade="all, delete-orphan")
    tracked: Mapped[list["TrackedRecord"]] = relationship(cascade="all, delete-orphan")
    dyndns_tokens: Mapped[list["DynDNSToken"]] = relationship(back_populates="zone", cascade="all, delete-orphan")
    service: Mapped["ZoneService | None"] = relationship(back_populates="zone", cascade="all, delete-orphan")


class ZoneRequest(Base):
    """A zone a project asked for in the portal's order wizard, waiting for the order's approval.

    It keeps the name from being handed to somebody else meanwhile and holds what the order must
    not carry: the credentials of a zone of the project's own. The portal's ``provision`` command
    turns it into a Zone; one that is never provisioned (order rejected or never placed) expires.
    """

    __tablename__ = "zone_requests"

    # Random; the order carries it as ``request`` so that the command finds this row.
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[int] = mapped_column(index=True)
    # The whole zone name; one request per name.
    name: Mapped[str] = mapped_column(String(255), unique=True)
    # Set for a sub-zone of a shared zone; otherwise backend, config and secrets describe the zone.
    shared_zone_id: Mapped[int | None] = mapped_column(ForeignKey("shared_zones.id"), default=None)
    backend: Mapped[str] = mapped_column(String(32), default="nsupdate")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    secrets_encrypted: Mapped[str] = mapped_column(Text, default="")
    default_ttl: Mapped[int] = mapped_column(default=3600)
    requester_sub: Mapped[str] = mapped_column(String(255))
    requester_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    shared_zone: Mapped[SharedZone | None] = relationship(back_populates="requests")


class ZoneService(Base):
    """The portal service instance a zone was provisioned for; terminating it there removes the zone."""

    __tablename__ = "zone_services"

    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"), primary_key=True)
    instance_id: Mapped[int] = mapped_column(unique=True)

    zone: Mapped[Zone] = relationship(back_populates="service")


class ProvisionerCommand(Base):
    """A command of the portal and its outcome, so that a repeated delivery is answered, not redone."""

    __tablename__ = "provisioner_commands"

    command_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    instance_id: Mapped[int] = mapped_column(index=True)
    command: Mapped[str] = mapped_column(String(16))
    # The driver event reported to the portal; empty until the command has been carried out.
    event: Mapped[str] = mapped_column(String(32), default="")
    external_id: Mapped[str] = mapped_column(String(255), default="")
    reason: Mapped[str] = mapped_column(String(255), default="")
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)


class Change(Base):
    """A requested or applied change of one RRset. Doubles as the audit log."""

    __tablename__ = "changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(10))  # create | update | delete
    name: Mapped[str] = mapped_column(String(255))  # relative to the zone, "@" for the apex
    rtype: Mapped[str] = mapped_column(String(10))
    ttl: Mapped[int | None] = mapped_column(default=None)
    values: Mapped[list] = mapped_column(JSON, default=list)
    # Snapshot {"ttl": int, "values": [...]} of the RRset when the change was requested.
    previous: Mapped[dict | None] = mapped_column(JSON, default=None)
    status: Mapped[str] = mapped_column(String(10), index=True)  # pending|applied|rejected|failed|cancelled
    source: Mapped[str] = mapped_column(String(10), default="ui")  # ui | dyndns
    comment: Mapped[str] = mapped_column(Text, default="")
    requester_sub: Mapped[str] = mapped_column(String(255))
    requester_name: Mapped[str] = mapped_column(String(255), default="")
    reviewer_sub: Mapped[str | None] = mapped_column(String(255), default=None)
    reviewer_name: Mapped[str | None] = mapped_column(String(255), default=None)
    review_comment: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    zone: Mapped[Zone] = relationship(back_populates="changes")


class TrackedRecord(Base):
    """RRsets this service has written. Used to list records when the server refuses AXFR."""

    __tablename__ = "tracked_records"
    __table_args__ = (UniqueConstraint("zone_id", "name", "rtype"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    rtype: Mapped[str] = mapped_column(String(10))
    ttl: Mapped[int]
    values: Mapped[list] = mapped_column(JSON, default=list)


class DynDNSToken(Base):
    __tablename__ = "dyndns_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))  # host the token may update, relative to the zone
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")
    ttl: Mapped[int] = mapped_column(default=60)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    last_ip: Mapped[str] = mapped_column(String(100), default="")

    zone: Mapped[Zone] = relationship(back_populates="dyndns_tokens")
