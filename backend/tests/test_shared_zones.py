"""Shared zones: who may use them, sub-zones in portal projects, scoping and release."""

import pytest

from app.dns import RRSet

from .conftest import PROJECT, FakeBackend, login, order_zone

EIC = "urn:test:eic:members"
# Eve's personal project in the portal.
EVE = 20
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
def eic(world):
    world.add_project(EVE, "eve", {"eve": "owner"}, personal=True)
    return login("eve", EIC)


def add_subzone(client, shared, name="portal", project=EVE):
    """Ordered in the portal and provisioned, as users get a sub-zone."""
    return order_zone(client, project, {"shared_zone_id": shared["id"], "name": name})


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
    assert eic.get("/api/me").json()["can_add_subzones"] is True
    assert outsider.get("/api/shared-zones").json() == []
    assert outsider.get("/api/me").json()["can_add_subzones"] is False
    assert outsider.get(f"/api/shared-zones/{shared['id']}/availability?name=x").status_code == 404
    assert add_subzone(outsider, shared, project=30).status_code == 404

    admin.put(f"/api/admin/shared-zones/{shared['id']}", json={**SHARED, "secrets": {}, "open_to_all": True})
    assert len(outsider.get("/api/shared-zones").json()) == 1
    assert add_subzone(outsider, shared, project=30).status_code == 201


def test_subzones_go_into_projects_the_caller_manages(shared, world, eic):
    world.teams[PROJECT]["eve"] = "member"
    assert add_subzone(eic, shared, project=PROJECT).status_code == 403  # a member there
    assert add_subzone(eic, shared, project=30).status_code == 404  # somebody else's project
    assert add_subzone(eic, shared, project=999).status_code == 404
    assert add_subzone(eic, shared).status_code == 201


def test_availability(shared, eic):
    check = lambda name: eic.get(f"/api/shared-zones/{shared['id']}/availability", params={"name": name}).json()  # noqa: E731
    assert check("Portal") == {"available": True, "fqdn": "portal.eicapp.cz", "reason": ""}
    assert "reserved" in check("www")["reason"]
    assert not check("a.b")["available"] and not check("-x")["available"] and not check("x_y")["available"]
    assert add_subzone(eic, shared).status_code == 201
    assert "taken" in check("portal")["reason"]
    assert add_subzone(eic, shared).status_code == 409
    assert add_subzone(eic, shared, "www").status_code == 409


def test_manager_uses_subzone_without_seeing_credentials(shared, eic, outsider, member):
    r = add_subzone(eic, shared)
    zone = r.json()
    assert zone == {**zone, "name": "portal.eicapp.cz", "shared_zone": "eicapp.cz", "config": None, "default_ttl": 600}
    assert zone["project_id"] == EVE
    project = eic.get(f"/api/projects/{EVE}")
    assert project.json()["role"] == "manager" and project.json()["personal"] is True
    assert "sh4red" not in r.text + project.text
    assert outsider.get(f"/api/projects/{EVE}").status_code == 404
    assert member.get(f"/api/zones/{zone['id']}/records").status_code == 404

    # The manager can neither reconfigure the sub-zone nor attach a zone with its own credentials.
    custom = {"name": "other.org", "backend": "fake", "secrets": {"key_secret": "x"}}
    assert eic.put(f"/api/zones/{zone['id']}", json={**custom, "name": "portal.eicapp.cz"}).status_code == 403
    assert eic.post(f"/api/projects/{EVE}/zones", json=custom).status_code == 403


def test_records_are_confined_to_the_subzone(shared, eic):
    seed("www")
    seed("other", "TXT", "not yours")
    zone = add_subzone(eic, shared).json()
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
    r = add_subzone(eic, shared)
    assert r.status_code == 409 and "already has DNS records" in r.json()["detail"]
    assert eic.get(f"/api/projects/{EVE}").json()["zones"] == []  # nothing half-created
    FakeBackend.listing = False  # cannot tell without zone transfer: allowed
    assert add_subzone(eic, shared).status_code == 201


def test_release_deletes_records_from_the_server(shared, eic, admin):
    seed("portalx")  # similar name, different sub-zone
    zone = add_subzone(eic, shared).json()
    for name in ("@", "a", "b.c"):
        eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "name": name, "type": "A", "values": ["192.0.2.9"]})
    seed("manual.portal", "TXT", "made with nsupdate by hand")

    FakeBackend.fail_delete = True
    assert admin.delete(f"/api/zones/{zone['id']}").status_code == 502
    assert len(eic.get(f"/api/projects/{EVE}").json()["zones"]) == 1  # kept
    FakeBackend.fail_delete = False

    assert admin.delete(f"/api/zones/{zone['id']}").json() == {"purged_names": 4, "purge_complete": True}
    assert set(FakeBackend.store) == {("eicapp.cz", "portalx", "A")}
    assert eic.get(f"/api/shared-zones/{shared['id']}/availability?name=portal").json()["available"]


def test_release_without_zone_transfer_uses_tracked_records(shared, eic, admin):
    zone = add_subzone(eic, shared).json()
    eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "name": "a", "type": "A", "values": ["192.0.2.9"]})
    seed("manual.portal")
    FakeBackend.listing = False
    assert admin.delete(f"/api/zones/{zone['id']}").json() == {"purged_names": 1, "purge_complete": False}
    assert set(FakeBackend.store) == {("eicapp.cz", "manual.portal", "A")}


def test_forced_release(shared, eic, admin):
    zone = add_subzone(eic, shared).json()
    eic.post(f"/api/zones/{zone['id']}/changes", json={"action": "create", "name": "a", "type": "A", "values": ["192.0.2.9"]})
    FakeBackend.fail_delete = True
    assert admin.delete(f"/api/zones/{zone['id']}").status_code == 502
    r = admin.delete(f"/api/zones/{zone['id']}?force=true")
    assert r.json() == {"purged_names": 0, "purge_complete": False}
    assert eic.get(f"/api/projects/{EVE}").json()["zones"] == []


def test_more_subzones_and_shared_zone_lifecycle(shared, admin, eic, zone, manager):
    first = add_subzone(eic, shared).json()
    r = add_subzone(eic, shared, "second")
    assert r.status_code == 201 and r.json()["name"] == "second.eicapp.cz"

    # A manager without the shared zone's entitlement cannot pull a sub-zone into their project.
    assert add_subzone(manager, shared, "third", project=PROJECT).status_code == 404

    # Custom zones cannot shadow a shared zone, and a shared zone cannot shadow existing zones.
    custom = {"backend": "fake", "secrets": {"key_secret": "x"}}
    assert admin.post(f"/api/projects/{PROJECT}/zones", json={**custom, "name": "x.eicapp.cz"}).status_code == 409
    assert admin.post("/api/admin/shared-zones", json={**SHARED, "name": "example.org"}).status_code == 409
    assert admin.post("/api/admin/shared-zones", json=SHARED).status_code == 409

    assert admin.get("/api/admin/shared-zones").json()[0]["subzones"] == 2
    assert admin.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 409
    for z in (first, r.json()):
        assert admin.delete(f"/api/zones/{z['id']}").status_code == 200
    assert admin.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 204


def test_dyndns_in_subzone(shared, eic):
    from fastapi.testclient import TestClient

    from app.main import app

    zone = add_subzone(eic, shared).json()
    token = eic.post(f"/api/zones/{zone['id']}/dyndns-tokens", json={"name": "home"}).json()
    assert token["fqdn"] == "home.portal.eicapp.cz"
    r = TestClient(app).get("/nic/update?hostname=home.portal.eicapp.cz&myip=198.51.100.3", auth=("x", token["token"]))
    assert r.text == "good 198.51.100.3\n"
    assert FakeBackend.store[("eicapp.cz", "home.portal", "A")].values == ["198.51.100.3"]
