# DNS Manager

Project-based management of DNS records over DNS dynamic updates (RFC 2136, the protocol behind
`nsupdate`), with an approval workflow and a DynDNS endpoint. API in FastAPI, UI in React on the
[e-INFRA CZ design system](https://github.com/CERIT-SC/design-system).

## Concepts

- **Project** – a set of zones plus a team. Whoever creates a project is its manager. A team can be
  attached as two `eduPersonEntitlement` values taken from the OIDC login: one grants the
  **manager** role, one the **member** role (set by administrators for now).
- **Shared zone** – a zone preconfigured by administrators (for example `eicapp.cz`), together with
  the entitlements whose holders may use it and a list of reserved names. Anyone allowed to use it
  can create a project with a **sub-zone** such as `my-app.eicapp.cz`. The project manages that
  name and everything under it through the shared zone's credentials, which it never sees. A
  sub-zone is a name scope, not a delegated zone: NS records cannot be created in it. Releasing a
  sub-zone (or deleting its project) deletes its records from the name server so the next owner
  starts clean.
- **Custom zone** – a DNS zone attached to a project with its own backend configuration. Today the
  only backend is `nsupdate` (name server, port, TSIG key name/algorithm/secret). The TSIG secret is
  encrypted at rest and never returned by the API; the rest of the configuration is visible to the
  project's managers. Only administrators create projects for custom zones.
- **Change** – create / update / delete of one record set (name + type → TTL and values).
  A manager's change is sent to the name server immediately. A member's change is a *request* that a
  manager approves (and thereby applies) or rejects. Every change is kept as an audit trail.
- **DynDNS token** – created by a manager for one host name; a device uses it to update that host's
  A/AAAA record without signing in.
- **Administrator** – holder of `ADMIN_ENTITLEMENT` (or listed in `ADMIN_SUBS`): manages shared
  zones, creates projects for custom zones, sets team entitlements, is manager everywhere.

| | member | manager | admin |
|---|---|---|---|
| View records, request changes, cancel own requests | ✓ | ✓ | ✓ |
| Change records directly, approve / reject requests | | ✓ | ✓ |
| DynDNS tokens; add and release sub-zones of shared zones they may use | | ✓ | ✓ |
| See and edit the nsupdate configuration of the project's custom zones | | ✓ | ✓ |
| Manage shared zones, projects with custom zones, team entitlements | | | ✓ |

Creating a project with a sub-zone is open to everyone allowed in a shared zone, whatever their
role elsewhere.

## Run it locally

```bash
docker compose -f dev/compose.yaml up --build
```

Opens on http://localhost:8080 with development sign-in and a throwaway BIND serving `dev.test`.
Sign in as `admin` and add `dev.test` under Administration → Shared zones (server `bind`, key
`dns-manager-dev`, secret from `dev/bind/named.conf`), or create a project with it as a custom zone. The zone `noaxfr.test` refuses zone transfers
and shows the partial-listing fallback. To act as a manager or member, put the project's entitlement
into the sign-in form.

Without Docker:

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]'
cp ../.env.example .env   # fill in; DEV_AUTH_ENABLED=true and COOKIE_SECURE=false for local use
.venv/bin/uvicorn app.main:app --reload
```

```bash
cd frontend && bun install && bun run dev   # proxies /api, /auth and /nic to :8000
```

Tests:

```bash
cd backend && .venv/bin/python -m pytest
```

`python -m tests.integration_bind <host> <port>` checks the nsupdate backend against the dev BIND.

## Configuration

Environment variables, see [.env.example](.env.example). Required: `SECRET_KEY`, `ENCRYPTION_KEY`,
`BASE_URL`, `OIDC_ISSUER`, `OIDC_CLIENT_ID` (+ `OIDC_CLIENT_SECRET`). Register
`<BASE_URL>/auth/callback` as the redirect URI at the identity provider and request the
`eduperson_entitlement` scope.

The image listens on port 8000, runs as UID 1000 and stores SQLite in the `/data` volume; set
`DATABASE_URL` for PostgreSQL. Tables are created at startup; there are no migrations yet, so a
schema change (new columns) needs a fresh database or a manual `ALTER TABLE`.

### Name server side

The TSIG key needs `allow-update` (or an `update-policy`) for the zone. If it is also allowed in
`allow-transfer`, the UI lists the whole zone; otherwise it lists only records written through this
service. For shared zones allow the transfer: without it the service cannot tell whether a new
sub-zone already has records, and releasing one only removes the records it wrote itself. See `dev/bind/named.conf` for a minimal BIND example. All traffic to the name server uses TCP.

## API

Interactive documentation is served at `/docs`. Browser sessions are cookie based; state-changing
requests must carry an `X-Requested-With` header.

| | |
|---|---|
| `GET /api/projects`, `POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}` | projects |
| `POST /api/projects/{id}/zones`, `PUT/DELETE /api/zones/{id}`, `POST /api/zones/{id}/check` | zones and their backend configuration |
| `GET /api/shared-zones`, `GET /api/shared-zones/{id}/availability`, `POST /api/projects/{id}/subzones` | shared zones the caller may use; sub-zones |
| `GET/POST /api/admin/shared-zones`, `PUT/DELETE /api/admin/shared-zones/{id}` | shared zone administration |
| `GET /api/zones/{id}/records` | read records |
| `POST /api/zones/{id}/changes` | create / update / delete a record (applied or queued by role) |
| `GET /api/projects/{id}/changes`, `POST /api/changes/{id}/approve\|reject\|cancel` | requests and history |
| `GET/POST /api/zones/{id}/dyndns-tokens`, `DELETE /api/dyndns-tokens/{id}` | DynDNS tokens |
| `GET /nic/update` (alias `/api/dyndns/update`) | DynDNS update |

### DynDNS

dyndns2-compatible. Authenticate with the token as the HTTP Basic password (any user name) or as a
Bearer token:

```bash
curl -u "token:$TOKEN" "https://dns.example.org/nic/update?hostname=home.example.org&myip=198.51.100.7"
```

`myip` may carry an IPv4 and an IPv6 address separated by a comma and defaults to the caller's
address. Answers: `good <ip>`, `nochg <ip>`, `badauth` (401), `nohost`, `notfqdn`, `dnserr`.

## Adding another backend

Subclass `DNSBackend` in `backend/app/dns/` (see `nsupdate.py`): define the `Config` and `Secrets`
models and the four operations, then register the class in `BACKENDS` in `backend/app/dns/__init__.py`.
Zones select a backend by its `kind`; `GET /api/backends` exposes the JSON schemas. The zone form in
the UI (`frontend/src/components/SettingsTab.tsx`) is currently written for nsupdate.

## Layout

```
backend/app      API: routers/, dns/ (backends and record validation), auth.py, models.py
backend/tests    unit tests (in-memory backend, mock OIDC provider) and the BIND integration script
frontend/src     UI: pages/, components/
dev/             compose stack and BIND test server
deploy/helm      Helm chart for Kubernetes (see deploy/helm/dns-manager/README.md)
```
