"""Development stand-in for the identity provider and the my.e-infra.cz portal API.

It serves just what DNS Manager asks them: OIDC metadata, token introspection and userinfo, and
the portal's ``/api/me/projects/`` and ``/api/projects/{id}/``. A user's access token is simply
their name: ``curl -H "Authorization: Bearer alice" http://localhost:8080/api/projects``.

Development only. Edit USERS and PROJECTS to try other set-ups.
"""

import time

from fastapi import FastAPI, HTTPException, Request

ISSUER = "http://portal:8000/oidc"
ADMIN_SCOPE = "portal-admin"
ENTITLEMENT = "urn:dev:dns-users"

USERS = {
    "admin": {"name": "Ada Admin", "scope": f"openid {ADMIN_SCOPE}", "entitlements": []},
    "alice": {"name": "Alice Owner", "scope": "openid", "entitlements": [ENTITLEMENT]},
    "bob": {"name": "Bob Member", "scope": "openid", "entitlements": [ENTITLEMENT]},
    "carol": {"name": "Carol Outsider", "scope": "openid", "entitlements": []},
}

# team: {user: "owner" | "member"}; a personal project has exactly one owner.
PROJECTS = {
    1: {"name": "admin", "personal": True, "team": {"admin": "owner"}},
    2: {"name": "alice", "personal": True, "team": {"alice": "owner"}},
    3: {"name": "bob", "personal": True, "team": {"bob": "owner"}},
    4: {"name": "carol", "personal": True, "team": {"carol": "owner"}},
    10: {"name": "Demo lab", "description": "A team project", "team": {"alice": "owner", "bob": "member"}},
    11: {"name": "Expired lab", "expired": True, "team": {"alice": "owner"}},
}

app = FastAPI(title="Portal and identity provider stub (development only)")


def _user(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or token not in USERS:
        raise HTTPException(401, "Unknown token")
    return token


def _project(project_id: int, **extra) -> dict:
    p = PROJECTS[project_id]
    personal = bool(p.get("personal"))
    return {
        "id": project_id,
        "name": p["name"],
        "description": p.get("description", ""),
        "team": None if personal else project_id,
        "team_name": None if personal else f"{p['name']} team",
        "owner": project_id if personal else None,
        "personal": personal,
        "expired": bool(p.get("expired")),
        **extra,
    }


@app.get("/oidc/.well-known/openid-configuration")
def metadata():
    return {
        "issuer": ISSUER,
        "introspection_endpoint": f"{ISSUER}/introspect",
        "userinfo_endpoint": f"{ISSUER}/userinfo",
    }


@app.post("/oidc/introspect")
async def introspect(request: Request):
    token = (await request.form()).get("token")
    user = USERS.get(token)
    if user is None:
        return {"active": False}
    return {
        "active": True,
        "sub": token,
        "client_id": "portal",
        "scope": user["scope"],
        "iss": ISSUER,
        "exp": int(time.time()) + 3600,
    }


@app.get("/oidc/userinfo")
def userinfo(request: Request):
    sub = _user(request)
    user = USERS[sub]
    return {"sub": sub, "name": user["name"], "email": f"{sub}@example.org", "eduperson_entitlement": user["entitlements"]}


@app.get("/api/me/projects/")
def my_projects(request: Request):
    sub = _user(request)
    mine = [_project(i, role=p["team"][sub]) for i, p in PROJECTS.items() if sub in p["team"]]
    return {"acknowledgement": {}, "data": mine}


@app.get("/api/projects/{project_id}/")
def project(project_id: int, request: Request):
    sub = _user(request)
    p = PROJECTS.get(project_id)
    if p is None or not (ADMIN_SCOPE in USERS[sub]["scope"].split() or sub in p["team"]):
        raise HTTPException(404, "Not found.")
    return {"acknowledgement": {}, "data": _project(project_id)}
