import os
import time

from cryptography.fernet import Fernet

ISSUER = "https://idp.test/oidc"
PORTAL = "https://portal.test/api"
ADMIN_SCOPE = "portal-admin"

os.environ.update(
    ENCRYPTION_KEY=Fernet.generate_key().decode(),
    DATABASE_URL="sqlite:///:memory:",
    OIDC_ISSUER=ISSUER,
    OIDC_CLIENT_ID="dns",
    OIDC_CLIENT_SECRET="secret",
    OIDC_ALLOWED_CLIENT_IDS="portal",
    PORTAL_API_URL=PORTAL,
    PORTAL_ADMIN_SCOPE=ADMIN_SCOPE,
    ADMIN_ENTITLEMENT="",
    ADMIN_SUBS="",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from app import portal, tokens  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.dns import BACKENDS, BackendError, DNSBackend, ListingUnavailable, RRSet  # noqa: E402
from app.main import app  # noqa: E402

# The team project most tests use: "mgr" owns it, "mem" is a plain member.
PROJECT = 10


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


class World:
    """The identity provider and the portal, as far as this service talks to them. Tests change it.

    A user's access token is their subject; ``login`` registers one.
    """

    def __init__(self):
        self.tokens: dict[str, dict] = {}
        self.userinfo: dict[str, dict] = {}
        # Portal projects by id, and who is on each: {project id: {sub: "owner" | "member"}}.
        self.projects: dict[int, dict] = {}
        self.teams: dict[int, dict[str, str]] = {}
        self.calls: list[str] = []
        self.idp_down = False
        self.portal_status = 200

    def add_project(self, project_id: int, name: str, team: dict[str, str], personal=False, expired=False, **more):
        self.projects[project_id] = {
            "id": project_id,
            "name": name,
            "description": "",
            "team": None if personal else project_id,
            "team_name": None if personal else f"{name} team",
            "owner": project_id if personal else None,
            "personal": personal,
            "expired": expired,
            **more,
        }
        self.teams[project_id] = team

    def idp(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if self.idp_down:
            raise httpx.ConnectError("down")
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200, json={"introspection_endpoint": f"{ISSUER}/introspect", "userinfo_endpoint": f"{ISSUER}/userinfo"}
            )
        if path.endswith("/introspect"):
            assert request.headers["authorization"].startswith("Basic ")
            claims = self.tokens.get(dict(httpx.QueryParams(request.content.decode()))["token"])
            if claims is None:
                return httpx.Response(200, json={"active": False})
            return httpx.Response(200, json={"active": True, "exp": int(time.time()) + 300, **claims})
        if path.endswith("/userinfo"):
            claims = self.tokens[request.headers["authorization"].removeprefix("Bearer ")]
            return httpx.Response(200, json={"sub": claims["sub"], **self.userinfo.get(claims["sub"], {})})
        return httpx.Response(404)

    def portal(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        if self.portal_status != 200:
            return httpx.Response(self.portal_status, json={"detail": "no"})
        claims = self.tokens[request.headers["authorization"].removeprefix("Bearer ")]
        sub, admin = claims["sub"], ADMIN_SCOPE in claims.get("scope", "").split()
        if path == "/api/me/projects/":
            mine = [{**p, "role": self.teams[i][sub]} for i, p in self.projects.items() if sub in self.teams[i]]
            return httpx.Response(200, json={"acknowledgement": {}, "data": mine})
        project = self.projects.get(int(path.removeprefix("/api/projects/").rstrip("/")))
        if project is None or not (admin or sub in self.teams[project["id"]]):
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, json={"acknowledgement": {}, "data": project})


world_now: World | None = None


def clear_caches() -> None:
    tokens.clear_cache()
    portal.clear_cache()


def login(sub: str, *entitlements: str, admin: bool = False) -> TestClient:
    """A client signed in as ``sub`` with an access token the fake identity provider knows."""
    scope = f"openid {ADMIN_SCOPE}" if admin else "openid"
    world_now.tokens[sub] = {"sub": sub, "client_id": "portal", "scope": scope, "iss": ISSUER}
    world_now.userinfo[sub] = {"name": sub.title(), "email": f"{sub}@example.org", "eduperson_entitlement": list(entitlements)}
    return TestClient(app, headers={"Authorization": f"Bearer {sub}"})


@pytest.fixture(autouse=True)
def world(monkeypatch):
    global world_now
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    FakeBackend.store = {}
    FakeBackend.listing = True
    FakeBackend.fail_delete = False

    w = world_now = World()
    w.add_project(PROJECT, "Proj", {"mgr": "owner", "mem": "member"})
    w.add_project(30, "out", {"out": "owner"}, personal=True)
    monkeypatch.setattr(tokens, "http", httpx.Client(transport=httpx.MockTransport(w.idp)))
    monkeypatch.setattr(portal, "http", httpx.Client(transport=httpx.MockTransport(w.portal)))
    clear_caches()
    yield w
    clear_caches()
    world_now = None


@pytest.fixture
def admin():
    return login("admin", admin=True)


@pytest.fixture
def manager():
    return login("mgr")


@pytest.fixture
def member():
    return login("mem")


@pytest.fixture
def outsider():
    """Has an account and a personal project in the portal, but is not on the team of PROJECT."""
    return login("out")


@pytest.fixture
def zone(admin, manager):
    """PROJECT with one zone of its own credentials; returns the zone as the manager sees it."""
    r = admin.post(
        f"/api/projects/{PROJECT}/zones",
        json={"name": "Example.ORG.", "backend": "fake", "config": {}, "secrets": {"key_secret": "s3cr3t"}},
    )
    assert r.status_code == 201, r.text
    return manager.get(f"/api/projects/{PROJECT}").json()["zones"][0]
