import pytest
from fastapi.testclient import TestClient

from app.dns.records import RecordError, normalize_name, validate
from app.main import app

from .conftest import MANAGERS, FakeBackend


def add(client, zone, **kw):
    body = {"action": "create", "name": "www", "type": "A", "values": ["192.0.2.1"], **kw}
    return client.post(f"/api/zones/{zone['id']}/changes", json=body)


def test_requires_login_and_csrf_header(zone, manager):
    assert TestClient(app).get("/api/projects").status_code == 401
    r = manager.post(f"/api/zones/{zone['id']}/changes", json={}, headers={"X-Requested-With": ""})
    assert r.status_code in (403, 422)
    bare = TestClient(app, cookies=manager.cookies)
    assert bare.get("/api/projects").status_code == 200
    assert bare.post(f"/api/zones/{zone['id']}/changes", json={}).status_code == 403


def test_visibility_by_role(zone, admin, manager, member, outsider):
    pid = zone["project_id"]
    assert outsider.get("/api/projects").json() == []
    assert outsider.get(f"/api/projects/{pid}").status_code == 404
    assert outsider.get(f"/api/zones/{zone['id']}/records").status_code == 404

    as_member = member.get(f"/api/projects/{pid}").json()
    assert as_member["role"] == "member"
    assert as_member["zones"][0]["config"] is None
    assert as_member["manager_entitlement"] is None

    as_manager = manager.get(f"/api/projects/{pid}").json()
    assert as_manager["role"] == "manager"
    assert as_manager["zones"][0]["name"] == "example.org"
    assert as_manager["zones"][0]["config"] == {"server": "ns.test"}
    assert "s3cr3t" not in manager.get(f"/api/projects/{pid}").text


def test_member_cannot_manage(zone, member):
    pid, zid = zone["project_id"], zone["id"]
    zone_body = {"name": "other.org", "backend": "fake", "secrets": {"key_secret": "x"}}
    assert member.post(f"/api/projects/{pid}/zones", json=zone_body).status_code == 403
    assert member.put(f"/api/zones/{zid}", json={**zone_body, "name": "example.org"}).status_code == 403
    assert member.delete(f"/api/zones/{zid}").status_code == 403
    assert member.post(f"/api/zones/{zid}/check").status_code == 403
    assert member.get(f"/api/zones/{zid}/dyndns-tokens").status_code == 403
    assert member.post(f"/api/zones/{zid}/dyndns-tokens", json={"name": "home"}).status_code == 403
    assert member.post("/api/projects", json={"slug": "x", "name": "X"}).status_code == 403


def test_only_admin_changes_team(zone, admin, manager):
    pid = zone["project_id"]
    assert manager.patch(f"/api/projects/{pid}", json={"description": "hi"}).status_code == 200
    assert manager.patch(f"/api/projects/{pid}", json={"member_entitlement": "urn:x"}).status_code == 403
    assert admin.patch(f"/api/projects/{pid}", json={"member_entitlement": "urn:x"}).status_code == 200
    assert manager.delete(f"/api/projects/{pid}").status_code == 403


def test_manager_crud_applies_immediately(zone, manager):
    r = add(manager, zone, values=["192.0.2.1", "192.0.2.2"])
    assert r.status_code == 201 and r.json()["status"] == "applied"
    assert add(manager, zone).status_code == 502  # already exists

    r = add(manager, zone, action="update", values=["192.0.2.9"], ttl=120)
    assert r.json()["previous"]["values"] == ["192.0.2.1", "192.0.2.2"]
    records = manager.get(f"/api/zones/{zone['id']}/records").json()
    assert records["source"] == "server"
    assert records["records"] == [
        {"name": "www", "fqdn": "www.example.org", "type": "A", "ttl": 120, "values": ["192.0.2.9"], "protected": False}
    ]

    assert add(manager, zone, action="delete", values=[]).status_code == 201
    assert manager.get(f"/api/zones/{zone['id']}/records").json()["records"] == []


def test_member_request_needs_approval(zone, manager, member):
    pid = zone["project_id"]
    r = add(member, zone, comment="please")
    assert r.status_code == 201 and r.json()["status"] == "pending"
    cid = r.json()["id"]
    assert FakeBackend.store == {}
    assert manager.get(f"/api/projects/{pid}").json()["pending_changes"] == 1

    assert member.post(f"/api/changes/{cid}/approve", json={}).status_code == 403
    assert member.post(f"/api/changes/{cid}/reject", json={}).status_code == 403

    r = manager.post(f"/api/changes/{cid}/approve", json={"comment": "ok"})
    assert r.json()["status"] == "applied" and r.json()["reviewer_name"] == "Mgr"
    assert ("example.org", "www", "A") in FakeBackend.store
    assert manager.post(f"/api/changes/{cid}/approve", json={}).status_code == 409


def test_reject_cancel_and_failed_retry(zone, manager, member):
    first = add(member, zone).json()["id"]
    assert manager.post(f"/api/changes/{first}/reject", json={"comment": "no"}).json()["status"] == "rejected"
    assert FakeBackend.store == {}

    second = add(member, zone).json()["id"]
    assert manager.post(f"/api/changes/{second}/cancel").status_code == 403
    assert member.post(f"/api/changes/{second}/cancel").json()["status"] == "cancelled"
    assert manager.post(f"/api/changes/{second}/approve", json={}).status_code == 409

    # An update of a record that does not exist fails on the server and can be retried later.
    third = add(member, zone, action="update").json()["id"]
    r = manager.post(f"/api/changes/{third}/approve", json={}).json()
    assert r["status"] == "failed" and r["error"]
    add(manager, zone)
    assert manager.post(f"/api/changes/{third}/approve", json={}).json()["status"] == "applied"

    statuses = [c["status"] for c in member.get(f"/api/projects/{zone['project_id']}/changes").json()]
    assert sorted(statuses) == ["applied", "applied", "cancelled", "rejected"]


def test_tracked_fallback_when_listing_unavailable(zone, manager):
    add(manager, zone)
    FakeBackend.listing = False
    r = manager.get(f"/api/zones/{zone['id']}/records").json()
    assert r["source"] == "tracked" and r["warning"]
    assert [x["fqdn"] for x in r["records"]] == ["www.example.org"]


def test_zone_update_keeps_secret_and_rejects_duplicates(zone, admin, manager):
    body = {"name": "example.org", "backend": "fake", "default_ttl": 300, "config": {"server": "ns2.test"}}
    r = manager.put(f"/api/zones/{zone['id']}", json=body)
    assert r.status_code == 200 and r.json()["config"] == {"server": "ns2.test"}
    assert add(manager, zone).json()["ttl"] == 300  # still works, so the stored secret survived

    dup = {"name": "example.org", "backend": "fake", "secrets": {"key_secret": "x"}}
    assert manager.post(f"/api/projects/{zone['project_id']}/zones", json=dup).status_code == 409
    assert manager.post(f"/api/projects/{zone['project_id']}/zones", json={**dup, "name": "x"}).status_code == 422
    nsupdate = {"name": "a.org", "config": {"server": "ns", "key_name": "k"}, "secrets": {"key_secret": "not base64!"}}
    assert manager.post(f"/api/projects/{zone['project_id']}/zones", json=nsupdate).status_code == 422


def test_dyndns(zone, manager):
    zid = zone["id"]
    r = manager.post(f"/api/zones/{zid}/dyndns-tokens", json={"name": "home", "ttl": 60})
    assert r.status_code == 201
    token = r.json()["token"]
    assert token and manager.get(f"/api/zones/{zid}/dyndns-tokens").json()[0]["token"] is None

    device = TestClient(app)
    assert device.get("/nic/update").status_code == 401
    assert device.get("/nic/update", auth=("x", "wrong")).text == "badauth\n"
    assert device.get("/nic/update?hostname=www.example.org&myip=198.51.100.7", auth=("x", token)).text == "nohost\n"
    assert device.get("/nic/update?myip=nonsense", auth=("x", token)).text == "notfqdn\n"

    ok = device.get("/nic/update?hostname=home.example.org&myip=198.51.100.7", auth=("x", token))
    assert ok.text == "good 198.51.100.7\n"
    assert FakeBackend.store[("example.org", "home", "A")].values == ["198.51.100.7"]
    assert device.get("/nic/update?myip=198.51.100.7", auth=("x", token)).text == "nochg 198.51.100.7\n"

    bearer = {"Authorization": f"Bearer {token}"}
    both = device.get("/api/dyndns/update?myip=198.51.100.8,2001:db8::1", headers=bearer)
    assert both.text == "good 198.51.100.8,2001:db8::1\n"
    assert FakeBackend.store[("example.org", "home", "AAAA")].values == ["2001:db8::1"]

    log = manager.get(f"/api/projects/{zone['project_id']}/changes").json()
    assert [c["source"] for c in log] == ["dyndns"] * 3

    tid = manager.get(f"/api/zones/{zid}/dyndns-tokens").json()[0]["id"]
    assert manager.delete(f"/api/dyndns-tokens/{tid}").status_code == 204
    assert device.get("/nic/update?myip=198.51.100.9", auth=("x", token)).status_code == 401


def test_admin_sees_everything(zone, admin):
    assert admin.get("/api/projects").json()[0]["role"] == "manager"
    assert MANAGERS == admin.get("/api/projects").json()[0]["manager_entitlement"]


def test_record_validation():
    assert normalize_name("example.org", "WWW.example.org.") == "www"
    assert normalize_name("example.org", "example.org") == "@"
    assert normalize_name("example.org", "*.dev") == "*.dev"
    for bad in ("www.other.org.", "a..b", "-x", "a.*"):
        with pytest.raises(RecordError):
            normalize_name("example.org", bad)

    v = lambda rtype, values, name="x": validate("example.org", "create", name, rtype, None, values, 300)  # noqa: E731
    assert v("CNAME", ["target"]) == ("x", "CNAME", 300, ["target.example.org."])
    assert v("MX", ["10 mail.other.net."])[3] == ["10 mail.other.net."]
    assert v("TXT", ['v=spf1 "quoted" -all'])[3] == ['v=spf1 "quoted" -all']
    assert v("AAAA", ["2001:DB8::1"])[3] == ["2001:db8::1"]
    for rtype, values, name in [
        ("A", ["999.1.1.1"], "x"),
        ("A", [], "x"),
        ("CNAME", ["a", "b"], "x"),
        ("NS", ["ns1.example.org."], "@"),
        ("SOA", ["x"], "x"),
    ]:
        with pytest.raises(RecordError):
            v(rtype, values, name)
