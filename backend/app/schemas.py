from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    sub: str
    name: str
    email: str
    is_admin: bool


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
    # Backend configuration is only present for managers; secrets are never returned.
    config: dict | None = None


class ProjectIn(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    manager_entitlement: str = Field(default="", max_length=500)
    member_entitlement: str = Field(default="", max_length=500)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    manager_entitlement: str | None = Field(default=None, max_length=500)
    member_entitlement: str | None = Field(default=None, max_length=500)


class ProjectOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    role: Literal["manager", "member"]
    manager_entitlement: str | None = None
    member_entitlement: str | None = None
    zones: list[ZoneOut]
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
