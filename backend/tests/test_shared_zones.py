"""Shared zones: who may use them, sub-zone projects, scoping and release."""

import pytest

from app.dns import RRSet

from .conftest import FakeBackend, login

EIC = "urn:test:eic:members"
SHARED = {
    "name": "eicapp.cz",
    "backend": "fake",
    "secrets": {"key_secret": "sh4red"},
    "allowed_entitlements": [EIC, "  "],
    "reserved": ["www", "API"],
    "default_ttl": 600,
}


@pytest.fixture
def shared(admin):
    r = admin.post("/api/admin/shared-zones", json=SHARED)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def eic():
    return login("eve", EIC)


def new_project(client, shared, name="portal", display="Image Portal"):
    return client.post("/api/projects", json={"name": display, "subzone": {"shared_zone_id": shared["id"], "name": name}})


def seed(name, rtype="A", value="192.0.2.1"):
    FakeBackend.store[("eicapp.cz", name, rtype)] = RRSet(name, rtype, 300, [value])


def test_admin_only_administration(shared, eic, manager):
    assert shared["reserved"] == ["api", "www"] and shared["allowed_entitlements"] == [EIC]
    for client in (eic, manager):
        assert client.get("/api/admin/shared-zones").status_code == 403
        assert client.post("/api/admin/shared-zones", json=SHARED).status_code == 403
        assert client.put(f"/api/admin/shared-zones/{shared['id']}", json=SHARED).status_code == 403
        assert client.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 403
        assert client.post(f"/api/admin/shared-zones/{shared['id']}/check").status_code == 403


def test_who_can_use(shared, admin, eic, outsider):
    assert [z["name"] for z in eic.get("/api/shared-zones").json()] == ["eicapp.cz"]
    assert set(eic.get("/api/shared-zones").json()[0]) == {"id", "name", "default_ttl"}  # no config
    assert eic.get("/api/me").json()["can_create_projects"] is True
    assert outsider.get("/api/shared-zones").json() == []
    assert outsider.get("/api/me").json()["can_create_projects"] is False
    assert outsider.get(f"/api/shared-zones/{shared['id']}/availability?name=x").status_code == 404
    assert new_project(outsider, shared).status_code == 404

    admin.put(f"/api/admin/shared-zones/{shared['id']}", json={**SHARED, "secrets": {}, "open_to_all": True})
    assert len(outsider.get("/api/shared-zones").json()) == 1
    assert new_project(outsider, shared).status_code == 201


def test_availability(shared, eic):
    check = lambda name: eic.get(f"/api/shared-zones/{shared['id']}/availability", params={"name": name}).json()  # noqa: E731
    assert check("Portal") == {"available": True, "fqdn": "portal.eicapp.cz", "reason": ""}
    assert "reserved" in check("www")["reason"]
    assert not check("a.b")["available"] and not check("-x")["available"] and not check("x_y")["available"]
    assert new_project(eic, shared).status_code == 201
    assert "taken" in check("portal")["reason"]
    assert new_project(eic, shared).status_code == 409
    assert new_project(eic, shared, "www").status_code == 409


def test_creator_manages_subzone_without_seeing_credentials(shared, eic, outsider, member):
    r = new_project(eic, shared)
    project = r.json()
    assert project["role"] == "manager" and project["slug"] == "portal" and project["custom_zones"] is False
    zone = project["zones"][0]
    assert zone == {**zone, "name": "portal.eicapp.cz", "shared_zone": "eicapp.cz", "config": None, "default_ttl": 600}
    assert "sh4red" not in r.text
    assert outsider.get(f"/api/projects/{project['id']}").status_code == 404
    assert member.get(f"/api/projects/{project['id']}").status_code == 404

    # The creator cannot reconfigure the sub-zone, attach a custom zone, or set team entitlements.
    custom = {"name": "other.org", "backend": "fake", "secrets": {"key_secret": "x"}}
    assert eic.put(f"/api/zones/{zone['id']}", json={**custom, "name": "portal.eicapp.cz"}).status_code == 403
    assert eic.post(f"/api/projects/{project['id']}/zones", json=custom).status_code == 403
    assert eic.patch(f"/api/projects/{project['id']}", json={"member_entitlement": "urn:x"}).status_code == 403
    assert eic.post("/api/projects", json={"name": "No zone"}).status_code == 403
    body = {"name": "X", "manager_entitlement": "urn:x", "subzone": {"shared_zone_id": shared["id"], "name": "x"}}
    assert eic.post("/api/projects", json=body).status_code == 403


def test_records_are_confined_to_the_subzone(shared, eic):
    seed("www")
    seed("other", "TXT", "not yours")
    zone = new_project(eic, shared).json()["zones"][0]
    change = lambda **kw: eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "ttl": 60, **kw})  # noqa: E731

    assert change(name="@", type="CNAME", values=["target.example.org."]).status_code == 201
    assert change(name="db", type="A", values=["192.0.2.5"]).json()["status"] == "applied"
    assert FakeBackend.store[("eicapp.cz", "portal", "CNAME")].values == ["target.example.org."]
    assert FakeBackend.store[("eicapp.cz", "db.portal", "A")].values == ["192.0.2.5"]

    listed = eic.get(f"/api/zones/{zone['id']}/records").json()["records"]
    assert [(r["fqdn"], r["type"]) for r in listed] == [("portal.eicapp.cz", "CNAME"), ("db.portal.eicapp.cz", "A")]

    assert change(name="www.eicapp.cz.", type="A", values=["192.0.2.6"]).status_code == 422  # outside
    assert change(name="sub", type="NS", values=["ns.evil.example."]).status_code == 422  # no delegation
    assert eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "delete", "name": "other", "type": "TXT"}).status_code == 502
    assert ("eicapp.cz", "www", "A") in FakeBackend.store and ("eicapp.cz", "other", "TXT") in FakeBackend.store


def test_subzone_with_existing_records_is_not_handed_out(shared, eic):
    seed("legacy.portal")
    r = new_project(eic, shared)
    assert r.status_code == 409 and "already has DNS records" in r.json()["detail"]
    assert eic.get("/api/projects").json() == []  # nothing half-created
    FakeBackend.listing = False  # cannot tell without zone transfer: allowed
    assert new_project(eic, shared).status_code == 201


def test_release_deletes_records_from_the_server(shared, eic):
    seed("portalx")  # similar name, different sub-zone
    project = new_project(eic, shared).json()
    zone = project["zones"][0]
    for name in ("@", "a", "b.c"):
        eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "name": name, "type": "A", "values": ["192.0.2.9"]})
    seed("manual.portal", "TXT", "made with nsupdate by hand")

    FakeBackend.fail_delete = True
    assert eic.delete(f"/api/zones/{zone['id']}").status_code == 502
    assert len(eic.get(f"/api/projects/{project['id']}").json()["zones"]) == 1  # kept
    FakeBackend.fail_delete = False

    assert eic.delete(f"/api/zones/{zone['id']}").json() == {"purged_names": 4, "purge_complete": True}
    assert set(FakeBackend.store) == {("eicapp.cz", "portalx", "A")}
    assert eic.get(f"/api/shared-zones/{shared['id']}/availability?name=portal").json()["available"]


def test_release_without_zone_transfer_uses_tracked_records(shared, eic):
    zone = new_project(eic, shared).json()["zones"][0]
    eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "name": "a", "type": "A", "values": ["192.0.2.9"]})
    seed("manual.portal")
    FakeBackend.listing = False
    assert eic.delete(f"/api/zones/{zone['id']}").json() == {"purged_names": 1, "purge_complete": False}
    assert set(FakeBackend.store) == {("eicapp.cz", "manual.portal", "A")}


def test_forced_release_and_project_deletion(shared, admin, eic):
    project = new_project(eic, shared).json()
    eic.post(f"/api/zones/{project['zones'][0]['id']}/changes", json={"action": "create", "name": "a", "type": "A", "values": ["192.0.2.9"]})
    FakeBackend.fail_delete = True
    assert eic.delete(f"/api/projects/{project['id']}").status_code == 502
    r = eic.delete(f"/api/projects/{project['id']}?force=true")
    assert r.json() == {"purged_names": 0, "purge_complete": False}
    assert eic.get("/api/projects").json() == []
    FakeBackend.fail_delete = False

    second = new_project(eic, shared, "two").json()
    eic.post(f"/api/zones/{second['zones'][0]['id']}/changes", json={"action": "create", "name": "@", "type": "A", "values": ["192.0.2.9"]})
    assert eic.delete(f"/api/projects/{second['id']}").json()["purged_names"] == 1
    assert ("eicapp.cz", "two", "A") not in FakeBackend.store


def test_more_subzones_and_shared_zone_lifecycle(shared, admin, eic, zone, manager):
    project = new_project(eic, shared).json()
    r = eic.post(f"/api/projects/{project['id']}/subzones", json={"shared_zone_id": shared["id"], "name": "second"})
    assert r.status_code == 201 and r.json()["name"] == "second.eicapp.cz"

    # A manager without the shared zone's entitlement cannot pull a sub-zone into their project.
    body = {"shared_zone_id": shared["id"], "name": "third"}
    assert manager.post(f"/api/projects/{zone['project_id']}/subzones", json=body).status_code == 404

    # Custom zones cannot shadow a shared zone, and a shared zone cannot shadow existing zones.
    custom = {"backend": "fake", "secrets": {"key_secret": "x"}}
    assert manager.post(f"/api/projects/{zone['project_id']}/zones", json={**custom, "name": "x.eicapp.cz"}).status_code == 409
    assert admin.post("/api/admin/shared-zones", json={**SHARED, "name": "example.org"}).status_code == 409
    assert admin.post("/api/admin/shared-zones", json=SHARED).status_code == 409

    assert admin.get("/api/admin/shared-zones").json()[0]["subzones"] == 2
    assert admin.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 409
    assert eic.delete(f"/api/projects/{project['id']}").status_code == 200
    assert admin.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 204


def test_dyndns_in_subzone(shared, eic):
    from fastapi.testclient import TestClient

    from app.main import app

    zone = new_project(eic, shared).json()["zones"][0]
    token = eic.post(f"/api/zones/{zone['id']}/dyndns-tokens", json={"name": "home"}).json()
    assert token["fqdn"] == "home.portal.eicapp.cz"
    r = TestClient(app).get("/nic/update?hostname=home.portal.eicapp.cz&myip=198.51.100.3", auth=("x", token["token"]))
    assert r.text == "good 198.51.100.3\n"
    assert FakeBackend.store[("eicapp.cz", "home.portal", "A")].values == ["198.51.100.3"]
