import itertools
import json
import os
import re
import time
from uuid import uuid4

from cryptography.fernet import Fernet

ISSUER = "https://idp.test/oidc"
PORTAL = "https://portal.test/api"
ADMIN_SCOPE = "portal-admin"
PROVISIONER_SECRET = "pr0visioner"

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
    PROVISIONER_SECRET=PROVISIONER_SECRET,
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
    fail_check = False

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
        if FakeBackend.fail_check:
            raise BackendError("bad key")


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
        # What this service reported to the portal about its commands, in order.
        self.driver_events: list[dict] = []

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
        driver = re.fullmatch(r"/api/service-instances/(\d+)/driver-events/", path)
        if driver:  # signed with the provisioner's secret instead of a user's token
            timestamp, _, signature = request.headers["x-einfra-signature"].removeprefix("t=").partition(",v1=")
            assert signature == portal.sign(timestamp, request.content.decode(), PROVISIONER_SECRET)
            self.driver_events.append({"instance": int(driver[1]), **json.loads(request.content)})
            return httpx.Response(200, json={})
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


def send_command(command: str, instance: int, project: int, spec: dict | None = None, **more):
    """Deliver a command the way the portal does after an order was approved (or terminated)."""
    payload = {
        "command_id": more.get("command_id") or str(uuid4()),
        "command": command,
        "service_instance": {
            "id": instance,
            "external_id": "",
            "spec": spec or {},
            "service_type": 1,
            "project": project,
            "state": "requested",
        },
    }
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    timestamp = str(more.get("timestamp") or int(time.time()))
    signature = portal.sign(timestamp, body, more.get("secret", PROVISIONER_SECRET))
    return TestClient(app).post(
        "/provisioner/commands",
        content=body,
        headers={"Content-Type": "application/json", "X-Einfra-Signature": f"t={timestamp},v1={signature}"},
    )


class Ordered:
    """Stands in for the HTTP answer of a direct creation: the zone an approved order produced."""

    status_code = 201

    def __init__(self, zone: dict, instance: int):
        self.zone, self.instance, self.text = zone, instance, json.dumps(zone)

    def json(self) -> dict:
        return self.zone


_instances = itertools.count(1000)


def order_zone(client: TestClient, project: int, body: dict):
    """A zone the way users get one: asked for in the order wizard, then provisioned on approval.
    Returns the refusal of the request, or the zone (see Ordered)."""
    r = client.post(f"/api/projects/{project}/zone-requests", json=body)
    if r.status_code != 201:
        return r
    request, instance = r.json(), next(_instances)
    spec = {"mode": "shared" if request["shared_zone"] else "own", "zone": request["name"], "request": request["id"]}
    assert send_command("provision", instance, project, spec).status_code == 202
    assert world_now.driver_events[-1]["event"] == "provision_succeeded", world_now.driver_events[-1]
    zones = client.get(f"/api/projects/{project}").json()["zones"]
    return Ordered(next(z for z in zones if z["name"] == request["name"]), instance)


@pytest.fixture(autouse=True)
def world(monkeypatch):
    global world_now
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    FakeBackend.store = {}
    FakeBackend.listing = True
    FakeBackend.fail_delete = False
    FakeBackend.fail_check = False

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
