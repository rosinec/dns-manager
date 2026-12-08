"""Zones ordered in the portal: asked for in the wizard, provisioned and terminated by its commands."""

import time
from datetime import timedelta

import pytest

from app.db import SessionLocal
from app.dns import RRSet
from app.dns.records import slugify
from app.models import ZoneRequest, now

from .conftest import PROJECT, PROVISIONER_SECRET, FakeBackend, clear_caches, login, order_zone, send_command

OWN = {"name": "Lab.Example.ORG.", "backend": "fake", "config": {"server": "ns.lab"}, "secrets": {"key_secret": "t0psecret"}}


@pytest.fixture
def shared(admin):
    body = {"name": "dev.test", "backend": "fake", "secrets": {"key_secret": "sh4red"}, "open_to_all": True}
    return admin.post("/api/admin/shared-zones", json=body).json()


def ask(client, shared, name="proj", project=PROJECT):
    return client.post(f"/api/projects/{project}/zone-requests", json={"shared_zone_id": shared["id"], "name": name})


def spec(request, **more):
    return {"mode": "shared" if request["shared_zone"] else "own", "zone": request["name"], "request": request["id"], **more}


def test_slug_is_the_project_name_as_a_label(world, manager):
    assert slugify("CF Biodata") == "cf-biodata"
    assert slugify("  Čeština & Žluťoučký_kůň!  ") == "cestina-zlutoucky-kun"
    assert slugify("x" * 70) == "x" * 63 and slugify("--") == ""
    world.add_project(11, "CF Biodata", {"mgr": "owner"})
    world.add_project(12, "Jana Nováková (personal)", {"mgr": "owner"}, personal=True)
    world.add_project(13, "***", {"mgr": "owner"})
    slugs = {p["id"]: p["slug"] for p in manager.get("/api/projects").json()}
    assert slugs == {PROJECT: "proj", 11: "cf-biodata", 12: "jana-novakova", 13: "project-13"}


def test_a_request_holds_the_name_until_the_order_is_approved(shared, world, manager, member, outsider):
    assert ask(member, shared).status_code == 403  # members do not order zones
    assert ask(outsider, shared).status_code == 404  # not their project
    r = ask(manager, shared, "Proj")
    assert r.status_code == 201, r.text
    request = r.json()
    assert request == {**request, "project_id": PROJECT, "name": "proj.dev.test", "shared_zone": "dev.test"}

    project = manager.get(f"/api/projects/{PROJECT}").json()
    assert project["zones"] == [] and [q["name"] for q in project["zone_requests"]] == ["proj.dev.test"]

    # Nobody else gets the name meanwhile; the project itself may ask again (the wizard was repeated).
    check = lambda client, **params: client.get(  # noqa: E731
        f"/api/shared-zones/{shared['id']}/availability", params={"name": "proj", **params}
    ).json()
    assert "requested" in check(outsider)["reason"] and "requested" in check(outsider, project_id=30)["reason"]
    assert check(manager, project_id=PROJECT)["available"]
    assert ask(outsider, shared, project=30).status_code == 409
    again = ask(manager, shared).json()
    assert again["id"] != request["id"]
    assert len(manager.get(f"/api/projects/{PROJECT}").json()["zone_requests"]) == 1

    # The first request is gone, so an order placed for it cannot be provisioned any more.
    assert send_command("provision", 1, PROJECT, spec(request)).status_code == 202
    assert world.driver_events[-1]["event"] == "provision_failed" and "Order it again" in world.driver_events[-1]["reason"]

    assert send_command("provision", 2, PROJECT, spec(again), command_id="c-2").status_code == 202
    assert world.driver_events[-1] == {
        "instance": 2, "event": "provision_succeeded", "command_id": "c-2", "external_id": "proj.dev.test"
    }  # fmt: skip
    project = manager.get(f"/api/projects/{PROJECT}").json()
    assert project["zone_requests"] == []
    assert [(z["name"], z["shared_zone"], z["service_instance"]) for z in project["zones"]] == [("proj.dev.test", "dev.test", 2)]


def test_a_zone_of_the_projects_own_keeps_its_credentials_out_of_the_order(world, manager, admin):
    FakeBackend.fail_check = True
    r = manager.post(f"/api/projects/{PROJECT}/zone-requests", json=OWN)
    assert r.status_code == 422 and "did not accept the credentials" in r.json()["detail"]
    FakeBackend.fail_check = False
    assert manager.post(f"/api/projects/{PROJECT}/zone-requests", json={**OWN, "secrets": {}}).status_code == 422

    r = manager.post(f"/api/projects/{PROJECT}/zone-requests", json=OWN)
    assert r.status_code == 201 and "t0psecret" not in r.text
    request = r.json()
    assert request["name"] == "lab.example.org" and request["shared_zone"] is None
    assert "t0psecret" not in manager.get(f"/api/projects/{PROJECT}").text
    with SessionLocal() as db:
        assert "t0psecret" not in db.get(ZoneRequest, request["id"]).secrets_encrypted

    # Another project cannot ask for the same zone, and an administrator cannot attach it elsewhere.
    world.add_project(11, "Other", {"mgr": "owner"})
    clear_caches()
    assert manager.post("/api/projects/11/zone-requests", json=OWN).status_code == 409
    assert admin.post("/api/projects/11/zones", json=OWN).status_code == 409

    assert send_command("provision", 5, PROJECT, spec(request)).status_code == 202
    assert world.driver_events[-1]["event"] == "provision_succeeded"
    zone = manager.get(f"/api/projects/{PROJECT}").json()["zones"][0]
    assert zone == {**zone, "name": "lab.example.org", "config": {"server": "ns.lab"}, "service_instance": 5}
    # The credentials came along: the zone works.
    change = {"action": "create", "name": "www", "type": "A", "values": ["192.0.2.1"]}
    assert manager.post(f"/api/zones/{zone['id']}/changes", json=change).json()["status"] == "applied"
    assert FakeBackend.store[("lab.example.org", "www", "A")].values == ["192.0.2.1"]


def test_requests_respect_shared_zone_rules(shared, admin, world, manager):
    admin.put(
        f"/api/admin/shared-zones/{shared['id']}",
        json={"name": "dev.test", "backend": "fake", "secrets": {}, "allowed_entitlements": ["urn:x"], "reserved": ["www"]},
    )
    assert ask(manager, shared).status_code == 404  # not open to them
    clear_caches()
    entitled = login("mgr", "urn:x")
    assert ask(entitled, shared, "www").status_code == 409
    assert ask(entitled, shared, "a.b").status_code == 409
    FakeBackend.store[("dev.test", "old.proj", "A")] = RRSet("old.proj", "A", 300, ["192.0.2.1"])
    assert "already has DNS records" in ask(entitled, shared).json()["detail"]
    world.projects[PROJECT]["expired"] = True
    world.teams[PROJECT]["exp"] = "owner"
    assert ask(login("exp", "urn:x"), shared, "fresh").status_code == 409  # read-only project


def test_commands_must_be_signed_by_the_portal(shared, manager, world):
    request = ask(manager, shared).json()
    assert send_command("provision", 1, PROJECT, spec(request), secret="wrong").status_code == 401
    assert send_command("provision", 1, PROJECT, spec(request), timestamp=int(time.time()) - 3600).status_code == 401
    assert send_command("reboot", 1, PROJECT).status_code == 422
    assert world.driver_events == [] and manager.get(f"/api/projects/{PROJECT}").json()["zones"] == []

    from fastapi.testclient import TestClient

    from app.main import app

    anonymous = TestClient(app)
    assert anonymous.post("/provisioner/commands", json={}).status_code == 401
    assert "/provisioner/commands" not in anonymous.get("/openapi.json").json()["paths"]


def test_the_endpoint_is_off_without_a_secret(monkeypatch, shared, manager):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "provisioner_secret", "")
    request = ask(manager, shared).json()
    assert send_command("provision", 1, PROJECT, spec(request), secret="").status_code == 503


def test_an_order_that_does_not_match_its_request_fails(shared, world, manager):
    request = ask(manager, shared).json()
    for instance, project, params in (
        (1, 30, spec(request)),  # another project's order
        (2, PROJECT, {**spec(request), "zone": "other.dev.test"}),
        (3, PROJECT, {"mode": "shared", "zone": "proj.dev.test"}),  # placed without the wizard
    ):
        assert send_command("provision", instance, project, params).status_code == 202
        assert world.driver_events[-1]["event"] == "provision_failed" and world.driver_events[-1]["instance"] == instance
    assert len(manager.get(f"/api/projects/{PROJECT}").json()["zone_requests"]) == 1  # still waiting for its own order


def test_a_request_expires(shared, world, manager, outsider):
    request = ask(manager, shared).json()
    with SessionLocal() as db:
        db.get(ZoneRequest, request["id"]).created_at = now() - timedelta(days=31)
        db.commit()
    assert manager.get(f"/api/projects/{PROJECT}").json()["zone_requests"] == []
    assert send_command("provision", 1, PROJECT, spec(request)).status_code == 202
    assert "expired" in world.driver_events[-1]["reason"]
    assert ask(outsider, shared, project=30).status_code == 201  # free again


def test_a_repeated_command_is_answered_but_not_redone(shared, world, manager):
    request = ask(manager, shared).json()
    world.portal_status = 502  # the outcome cannot be reported
    assert send_command("provision", 7, PROJECT, spec(request), command_id="c-7").status_code == 202
    world.portal_status = 200
    assert world.driver_events == []
    assert len(manager.get(f"/api/projects/{PROJECT}").json()["zones"]) == 1  # done all the same

    for _ in range(2):  # the portal sends it again, as it does when it hears nothing
        assert send_command("provision", 7, PROJECT, spec(request), command_id="c-7").status_code == 202
    assert [e["event"] for e in world.driver_events] == ["provision_succeeded"] * 2
    assert {e["external_id"] for e in world.driver_events} == {"proj.dev.test"}
    assert len(manager.get(f"/api/projects/{PROJECT}").json()["zones"]) == 1


def test_terminating_the_service_removes_the_zone(shared, world, manager, admin):
    ordered = order_zone(manager, PROJECT, {"shared_zone_id": shared["id"], "name": "proj"})
    zone = ordered.json()
    change = {"action": "create", "name": "www", "type": "A", "values": ["192.0.2.1"]}
    assert manager.post(f"/api/zones/{zone['id']}/changes", json=change).json()["status"] == "applied"

    # Not removed here: the portal would go on showing a running service.
    r = manager.delete(f"/api/zones/{zone['id']}")
    assert r.status_code == 409 and "My services" in r.json()["detail"]

    for command in ("suspend", "resume"):  # nothing to do for a zone
        assert send_command(command, ordered.instance, PROJECT).status_code == 202
        assert world.driver_events[-1]["event"] == f"{command}_succeeded"
    assert len(manager.get(f"/api/projects/{PROJECT}").json()["zones"]) == 1

    FakeBackend.fail_delete = True  # the name server is down: the service ends all the same
    assert send_command("terminate", ordered.instance, PROJECT).status_code == 202
    assert world.driver_events[-1] == {**world.driver_events[-1], "event": "terminate_succeeded", "instance": ordered.instance}
    assert manager.get(f"/api/projects/{PROJECT}").json()["zones"] == []
    assert send_command("terminate", ordered.instance, PROJECT).status_code == 202  # nothing left: still fine
    assert world.driver_events[-1]["event"] == "terminate_succeeded"

    FakeBackend.fail_delete = False
    again = order_zone(manager, PROJECT, {"shared_zone_id": shared["id"], "name": "proj2"})
    manager.post(f"/api/zones/{again.json()['id']}/changes", json=change)
    assert ("dev.test", "www.proj2", "A") in FakeBackend.store
    send_command("terminate", again.instance, PROJECT)
    assert ("dev.test", "www.proj2", "A") not in FakeBackend.store  # records went with it
    assert admin.get(f"/api/shared-zones/{shared['id']}/availability?name=proj2").json()["available"]


def test_only_administrators_attach_zones_directly(shared, manager, admin):
    body = {"shared_zone_id": shared["id"], "name": "direct"}
    assert manager.post(f"/api/projects/{PROJECT}/subzones", json=body).status_code == 403
    r = admin.post(f"/api/projects/{PROJECT}/subzones", json=body)
    assert r.status_code == 201 and r.json()["service_instance"] is None
    assert manager.delete(f"/api/zones/{r.json()['id']}").status_code == 200  # not a portal service


def test_a_request_can_be_withdrawn(shared, manager, member, outsider):
    request = ask(manager, shared).json()
    assert outsider.delete(f"/api/zone-requests/{request['id']}").status_code == 404
    assert member.delete(f"/api/zone-requests/{request['id']}").status_code == 403
    assert manager.delete(f"/api/zone-requests/{request['id']}").status_code == 204
    assert manager.delete(f"/api/zone-requests/{request['id']}").status_code == 404
    assert ask(outsider, shared, project=30).status_code == 201


def test_a_shared_zone_takes_its_requests_with_it(shared, admin, manager):
    ask(manager, shared)
    assert admin.delete(f"/api/admin/shared-zones/{shared['id']}").status_code == 204
    assert manager.get(f"/api/projects/{PROJECT}").json()["zone_requests"] == []


def test_signature_matches_the_portals_scheme():
    import hashlib
    import hmac

    from app.portal import sign

    assert sign("1700000000", '{"a":1}', PROVISIONER_SECRET) == hmac.new(
        PROVISIONER_SECRET.encode(), b'1700000000.{"a":1}', hashlib.sha256
    ).hexdigest()


def test_a_project_created_a_moment_ago_is_found(world, manager):
    """The order wizard sends users here right after creating a project in the portal."""
    assert manager.get(f"/api/projects/{PROJECT}").status_code == 200  # their projects are cached now
    world.add_project(12, "CF Biodata", {"mgr": "owner"})
    assert manager.get("/api/projects/12").json()["slug"] == "cf-biodata"
    # A project that is not theirs is not looked for at the portal again and again.
    assert manager.get("/api/projects/99").status_code == 404
    asked = world.calls.count("/api/me/projects/")
    assert manager.get("/api/projects/99").status_code == 404
    assert world.calls.count("/api/me/projects/") == asked
