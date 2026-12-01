import os

from cryptography.fernet import Fernet

os.environ.update(
    SECRET_KEY="test-secret",
    ENCRYPTION_KEY=Fernet.generate_key().decode(),
    DATABASE_URL="sqlite:///:memory:",
    DEV_AUTH_ENABLED="true",
    COOKIE_SECURE="false",
    ADMIN_ENTITLEMENT="urn:test:admins",
    OIDC_ISSUER="",
    STATIC_DIR="",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.dns import BACKENDS, BackendError, DNSBackend, ListingUnavailable, RRSet  # noqa: E402
from app.main import app  # noqa: E402

MANAGERS = "urn:test:proj:managers"
MEMBERS = "urn:test:proj:members"


class FakeBackend(DNSBackend):
    """In-memory zone with the same create/update/delete preconditions as RFC 2136."""

    kind = "fake"
    store: dict[tuple[str, str, str], RRSet] = {}
    listing = True
    fail_delete = False

    class Config(BaseModel):
        server: str = "ns.test"

    class Secrets(BaseModel):
        key_secret: str

    def list_records(self):
        if not FakeBackend.listing:
            raise ListingUnavailable("transfer refused")
        return [r for (zone, _, _), r in self.store.items() if zone == self.zone]

    def get_rrset(self, name, rtype):
        return self.store.get((self.zone, name, rtype))

    def apply(self, action, rrset):
        key = (self.zone, rrset.name, rrset.rtype)
        if action == "create" and key in self.store:
            raise BackendError("already exists")
        if action in ("update", "delete") and key not in self.store:
            raise BackendError("does not exist")
        if action == "delete":
            del self.store[key]
        else:
            self.store[key] = rrset

    def delete_names(self, names):
        if FakeBackend.fail_delete:
            raise BackendError("server unreachable")
        for key in [k for k in self.store if k[0] == self.zone and k[1] in names]:
            del self.store[key]

    def check(self):
        pass


BACKENDS["fake"] = FakeBackend


def login(sub: str, *entitlements: str) -> TestClient:
    client = TestClient(app, headers={"X-Requested-With": "test"})
    r = client.post("/auth/dev-login", json={"sub": sub, "name": sub.title(), "entitlements": list(entitlements)})
    assert r.status_code == 204
    return client


@pytest.fixture(autouse=True)
def fresh():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    FakeBackend.store = {}
    FakeBackend.listing = True
    FakeBackend.fail_delete = False


@pytest.fixture
def admin():
    return login("admin", "urn:test:admins")


@pytest.fixture
def manager():
    return login("mgr", MANAGERS)


@pytest.fixture
def member():
    return login("mem", MEMBERS)


@pytest.fixture
def outsider():
    return login("out", "urn:test:other")


@pytest.fixture
def zone(admin, manager):
    """A project with one zone; returns the zone as the manager sees it."""
    r = admin.post(
        "/api/projects",
        json={"slug": "proj", "name": "Proj", "manager_entitlement": MANAGERS, "member_entitlement": MEMBERS},
    )
    assert r.status_code == 201, r.text
    r = manager.post(
        f"/api/projects/{r.json()['id']}/zones",
        json={"name": "Example.ORG.", "backend": "fake", "config": {}, "secrets": {"key_secret": "s3cr3t"}},
    )
    assert r.status_code == 201, r.text
    return r.json()
