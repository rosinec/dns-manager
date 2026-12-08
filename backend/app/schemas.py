from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    sub: str
    name: str
    email: str
    is_admin: bool
    # Administrators, and anyone allowed in at least one shared zone.
    can_add_subzones: bool
    # Where devices send DynDNS updates; empty when PUBLIC_URL is not set.
    dyndns_url: str = ""


class CheckResult(BaseModel):
    """Outcome of trying a zone's credentials against its name server."""

    ok: bool
    detail: str


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    backend: str = "nsupdate"
    default_ttl: int = Field(default=3600, ge=1, le=604800)
    config: dict = {}
    # Omit (or send empty values) on update to keep the stored secrets.
    secrets: dict = {}


class ZoneOut(BaseModel):
    id: int
    project_id: int
    name: str
    backend: str
    default_ttl: int
    # Backend configuration is only present for managers of zones with their own credentials;
    # secrets are never returned.
    config: dict | None = None
    # Name of the shared zone this is a sub-zone of, if any.
    shared_zone: str | None = None
    # The portal service instance the zone was ordered as, if any. Such a zone is removed by
    # terminating the service in the portal, not here.
    service_instance: int | None = None


class SharedZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    backend: str = "nsupdate"
    default_ttl: int = Field(default=3600, ge=1, le=604800)
    config: dict = {}
    secrets: dict = {}
    allowed_entitlements: list[str] = []
    open_to_all: bool = False
    reserved: list[str] = []


class SharedZoneOut(BaseModel):
    """What users who may use a shared zone see."""

    id: int
    name: str
    default_ttl: int


class SharedZoneAdminOut(SharedZoneOut):
    backend: str
    config: dict
    allowed_entitlements: list[str]
    open_to_all: bool
    reserved: list[str]
    subzones: int


class SubzoneIn(BaseModel):
    shared_zone_id: int
    name: str = Field(min_length=1, max_length=63)


class ZoneRequestIn(BaseModel):
    """A zone asked for in the portal's order wizard, before the order is placed."""

    # Set: the sub-zone ``name`` (one label) of that shared zone. Not set: ``name`` is a zone of
    # the project's own and backend, config and secrets say how to reach its name server.
    shared_zone_id: int | None = None
    name: str = Field(min_length=1, max_length=255)
    backend: str = "nsupdate"
    default_ttl: int = Field(default=3600, ge=1, le=604800)
    config: dict = {}
    # Write-only; kept encrypted until the order is approved, then they become the zone's.
    secrets: dict = {}


class ZoneRequestOut(BaseModel):
    # Goes into the order as its ``request`` parameter.
    id: str
    project_id: int
    # The whole zone name, the order's ``zone`` parameter.
    name: str
    shared_zone: str | None
    created_at: datetime
    # Without an approved order by then, the name is free again.
    expires_at: datetime


class Availability(BaseModel):
    available: bool
    fqdn: str = ""
    reason: str = ""


class ZoneRemoved(BaseModel):
    # Sub-zones of shared zones only: how many names were deleted from the name server, and
    # whether the server could be asked for the full list (otherwise only tracked records).
    purged_names: int = 0
    purge_complete: bool = True


class ProjectOut(BaseModel):
    """A project of the my.e-infra.cz portal, with the caller's role and its zones here."""

    # The portal's project id.
    id: int
    name: str
    description: str
    role: Literal["manager", "member"]
    personal: bool
    team_name: str | None
    # Expired in the portal: read-only here too (DynDNS tokens keep updating their hosts).
    expired: bool
    # False when the portal no longer returns the project; only administrators see such projects.
    in_portal: bool
    # The project's name as a DNS label ("CF Biodata" -> "cf-biodata"): the sub-zone name the
    # order wizard proposes.
    slug: str
    zones: list[ZoneOut]
    # Zones ordered in the portal that wait for the order's approval.
    zone_requests: list[ZoneRequestOut] = []
    pending_changes: int


class RecordOut(BaseModel):
    name: str
    fqdn: str
    type: str
    ttl: int
    values: list[str]
    protected: bool = False


class RecordList(BaseModel):
    # "server": live zone transfer; "tracked": only records written through this service.
    source: Literal["server", "tracked"]
    warning: str = ""
    records: list[RecordOut]


class ChangeIn(BaseModel):
    action: Literal["create", "update", "delete"]
    name: str = Field(max_length=255)
    type: str = Field(max_length=10)
    ttl: int | None = None
    values: list[str] = []
    comment: str = Field(default="", max_length=2000)


class ReviewIn(BaseModel):
    comment: str = Field(default="", max_length=2000)


class ChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    zone_id: int
    zone_name: str
    action: str
    name: str
    type: str
    ttl: int | None
    values: list[str]
    previous: dict | None
    status: str
    source: str
    comment: str
    requester_sub: str
    requester_name: str
    reviewer_name: str | None
    review_comment: str
    error: str
    created_at: datetime
    reviewed_at: datetime | None


class DynDNSTokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=255)
    ttl: int = Field(default=60, ge=1, le=86400)


class DynDNSTokenOut(BaseModel):
    id: int
    zone_id: int
    name: str
    fqdn: str
    description: str
    ttl: int
    created_by: str
    created_at: datetime
    last_used_at: datetime | None
    last_ip: str
    # Only present in the response to creation; it cannot be retrieved later.
    token: str | None = None
