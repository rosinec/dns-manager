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


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    # eduPersonEntitlement values that grant the manager / member role in this project.
    manager_entitlement: Mapped[str] = mapped_column(String(500), default="")
    member_entitlement: Mapped[str] = mapped_column(String(500), default="")
    # OIDC subjects that are managers regardless of entitlements (the creator of the project).
    manager_subs: Mapped[list] = mapped_column(JSON, default=list)
    # Whether managers may attach zones with their own credentials (projects set up by administrators).
    custom_zones: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    zones: Mapped[list["Zone"]] = relationship(back_populates="project", cascade="all, delete-orphan")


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


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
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

    project: Mapped[Project] = relationship(back_populates="zones")
    shared_zone: Mapped[SharedZone | None] = relationship(back_populates="subzones")
    changes: Mapped[list["Change"]] = relationship(back_populates="zone", cascade="all, delete-orphan")
    tracked: Mapped[list["TrackedRecord"]] = relationship(cascade="all, delete-orphan")
    dyndns_tokens: Mapped[list["DynDNSToken"]] = relationship(back_populates="zone", cascade="all, delete-orphan")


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


class UserSession(Base):
    """Server-side login session; the cookie only carries the id."""

    __tablename__ = "sessions"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
