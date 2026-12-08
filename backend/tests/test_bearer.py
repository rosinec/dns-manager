"""Sign-in with an access token: introspection, userinfo, administrators, caching."""

import time

from app.auth import User
from app.config import get_settings

from .conftest import PROJECT, login


def test_token_signs_in_with_profile_from_userinfo(world):
    me = login("alice").get("/api/me")
    assert me.status_code == 200
    assert me.json() == {
        "sub": "alice", "name": "Alice", "email": "alice@example.org", "is_admin": False, "can_add_subzones": False,
        "dyndns_url": "",
    }  # fmt: skip


def test_dyndns_address_comes_from_the_public_url(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_url", "https://dns.example.org/")
    assert login("alice").get("/api/me").json()["dyndns_url"] == "https://dns.example.org/nic/update"


def test_operation_ids_are_the_handler_names():
    """The portal generates its client from the schema; the names must stay readable and unique."""
    from app.main import app

    ids = [op["operationId"] for path in app.openapi()["paths"].values() for op in path.values()]
    assert len(ids) == len(set(ids))
    assert {"read_me", "list_projects", "add_subzone", "submit_change", "revoke_dyndns_token"} <= set(ids)


def test_administrators_by_scope_entitlement_or_subject(world, monkeypatch):
    assert login("root", admin=True).get("/api/me").json()["is_admin"] is True
    assert login("alice", "urn:test:admins").get("/api/me").json()["is_admin"] is False
    monkeypatch.setattr(get_settings(), "admin_entitlement", "urn:test:admins")
    assert login("alice", "urn:test:admins").get("/api/me").json()["is_admin"] is True
    monkeypatch.setattr(get_settings(), "admin_subs", "bob, carol")
    assert login("carol").get("/api/me").json()["is_admin"] is True


def test_unknown_token_is_refused(world):
    client = login("alice")
    del world.tokens["alice"]
    r = client.get("/api/me")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


def test_expired_token_is_refused(world):
    client = login("alice")
    world.tokens["alice"]["exp"] = int(time.time()) - 1
    assert client.get("/api/me").status_code == 401


def test_token_of_another_client_is_refused(world):
    client = login("alice")
    world.tokens["alice"]["client_id"] = "some-other-service"
    assert client.get("/api/me").status_code == 401


def test_token_of_another_issuer_is_refused(world):
    client = login("alice")
    world.tokens["alice"]["iss"] = "https://elsewhere.test"
    assert client.get("/api/me").status_code == 401


def test_tokens_are_refused_without_a_client_secret(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "oidc_client_secret", "")
    assert login("alice").get("/api/me").status_code == 401
    assert world.calls == []


def test_identity_provider_down_is_not_a_bad_token(world):
    world.idp_down = True
    assert login("alice").get("/api/me").status_code == 503


def test_verified_token_is_cached(world):
    client = login("alice")
    assert client.get("/api/me").status_code == 200
    asked = len(world.calls)
    assert client.get("/api/me").status_code == 200
    assert len(world.calls) == asked


def test_userinfo_of_another_subject_is_ignored(world):
    client = login("alice")
    world.userinfo["alice"] = {"sub": "mallory", "name": "Mallory"}
    assert client.get("/api/me").json()["name"] == "alice"


def test_portal_answers_are_cached_per_token(world, manager, member):
    assert manager.get(f"/api/projects/{PROJECT}").json()["role"] == "manager"
    assert manager.get(f"/api/projects/{PROJECT}").json()["role"] == "manager"
    assert member.get(f"/api/projects/{PROJECT}").json()["role"] == "member"
    assert world.calls.count("/api/me/projects/") == 2


def test_projects_with_an_unknown_portal_role_grant_nothing(world):
    world.teams[PROJECT]["alice"] = "observer"
    client = login("alice")
    assert client.get("/api/projects").json() == []
    assert client.get(f"/api/projects/{PROJECT}").status_code == 404


def test_token_stays_out_of_repr():
    assert "s3cret-token" not in repr(User("s", "n", "e", [], token="s3cret-token"))
