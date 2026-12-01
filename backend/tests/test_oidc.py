"""OIDC authorization-code login against a minimal in-process identity provider."""

import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey

from app.auth import oauth
from app.config import get_settings
from app.main import app

PORT = 9911
ISSUER = f"http://127.0.0.1:{PORT}"
ENTITLEMENTS = ["urn:test:proj:managers", "urn:test:something:else"]


def make_idp() -> FastAPI:
    idp = FastAPI()
    key = RSAKey.generate_key(2048, parameters={"kid": "test"})
    nonces: dict[str, str] = {}

    @idp.get("/.well-known/openid-configuration")
    def metadata():
        return {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "userinfo_endpoint": f"{ISSUER}/userinfo",
            "jwks_uri": f"{ISSUER}/jwks",
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    @idp.get("/jwks")
    def jwks():
        return {"keys": [key.as_dict(private=False)]}

    @idp.get("/authorize")
    def authorize(redirect_uri: str, state: str, nonce: str = ""):
        nonces["code-1"] = nonce
        return RedirectResponse(f"{redirect_uri}?code=code-1&state={state}")

    @idp.post("/token")
    async def token(request: Request):
        code = parse_qs((await request.body()).decode())["code"][0]
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": "client-1", "sub": "user-1", "iat": now, "exp": now + 300, "nonce": nonces[code]}
        return {
            "access_token": "at-1",
            "token_type": "Bearer",
            "id_token": jwt.encode({"alg": "RS256", "kid": "test"}, claims, key),
        }

    @idp.get("/userinfo")
    def userinfo(request: Request):
        assert request.headers["authorization"] == "Bearer at-1"
        # Entitlements only come from userinfo, as with most eduGAIN-style providers.
        return {"sub": "user-1", "name": "Uma User", "email": "uma@example.org", "eduperson_entitlement": ENTITLEMENTS}

    return idp


@pytest.fixture
def idp():
    server = uvicorn.Server(uvicorn.Config(make_idp(), host="127.0.0.1", port=PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)

    s = get_settings()
    s.oidc_issuer, s.oidc_client_id, s.oidc_client_secret = ISSUER, "client-1", "secret"
    s.base_url = "http://testserver"
    oauth.register(
        "oidc",
        overwrite=True,
        client_id="client-1",
        client_secret="secret",
        server_metadata_url=f"{ISSUER}/.well-known/openid-configuration",
        client_kwargs={"scope": s.oidc_scopes, "code_challenge_method": "S256"},
    )
    yield
    s.oidc_issuer = s.oidc_client_id = ""
    server.should_exit = True
    thread.join()


def test_login_roundtrip(idp, admin):
    project = admin.post(
        "/api/projects", json={"slug": "proj", "name": "Proj", "manager_entitlement": "urn:test:proj:managers"}
    ).json()

    browser = TestClient(app, headers={"X-Requested-With": "test"}, follow_redirects=False)
    assert browser.get("/api/me").status_code == 401

    to_idp = browser.get("/auth/login")
    assert to_idp.status_code == 302
    query = parse_qs(urlparse(to_idp.headers["location"]).query)
    assert query["redirect_uri"] == ["http://testserver/auth/callback"]
    assert query["code_challenge_method"] == ["S256"] and "eduperson_entitlement" in query["scope"][0]

    back = httpx.get(to_idp.headers["location"], follow_redirects=False)
    done = browser.get(back.headers["location"])
    assert done.status_code in (302, 307) and done.headers["location"] == "/"

    me = browser.get("/api/me").json()
    assert me == {"sub": "user-1", "name": "Uma User", "email": "uma@example.org", "is_admin": False, "can_create_projects": False}
    assert browser.get(f"/api/projects/{project['id']}").json()["role"] == "manager"

    assert browser.post("/auth/logout").status_code == 204
    assert browser.get("/api/me").status_code == 401


def test_callback_with_forged_state_is_rejected(idp):
    browser = TestClient(app, follow_redirects=False)
    browser.get("/auth/login")
    r = browser.get("/auth/callback?code=code-1&state=forged")
    assert r.headers["location"] == "/login?error=1"
    assert browser.get("/api/me").status_code == 401
