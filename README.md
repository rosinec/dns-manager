# DNS Manager

Management of DNS records in the projects of the [my.e-infra.cz](https://my.e-infra.cz) portal, over
DNS dynamic updates (RFC 2136, the protocol behind `nsupdate`), with an approval workflow and a
DynDNS endpoint. This repository is the API (FastAPI); its UI is part of the portal.

## Concepts

- **Project** – lives in the portal, together with its team. This service keeps no projects of its
  own: a zone only stores the portal's project id, and on every request the caller's projects and
  role are asked from the portal with the caller's own access token. A portal **owner** (of a
  personal project, or of the project's team) is a **manager** here, a portal **member** is a
  **member**. A project that has expired in the portal is read-only here as well; DynDNS tokens
  keep updating their hosts.
- **Shared zone** – a zone preconfigured by administrators (for example `eicapp.cz`), together with
  the entitlements whose holders may use it and a list of reserved names. Anyone allowed to use it
  can order a **sub-zone** such as `my-app.eicapp.cz` for a project they manage. The project manages
  that name and everything under it through the shared zone's credentials, which it never sees. A
  sub-zone is a name scope, not a delegated zone: NS records cannot be created in it. Releasing a
  sub-zone deletes its records from the name server so the next owner starts clean.
- **Custom zone** – a DNS zone of the project's own, with its own backend configuration. Today the
  only backend is `nsupdate` (name server, port, TSIG key name/algorithm/secret). The TSIG secret is
  encrypted at rest and never returned by the API; the rest of the configuration is visible to the
  project's managers, who may edit it.
- **Order** – how a project gets a zone of either kind: as the portal's *DNS* service (see
  [Orders](#orders)). The portal's order wizard first asks this service for the zone (a **zone
  request**), which holds the name for the project and, for a custom zone, keeps its credentials
  encrypted here, because an order must not carry secrets. The proposed sub-zone name is the
  project's name as a DNS label (`CF Biodata` → `cf-biodata`). Once an administrator of the portal
  approves the order, the portal tells this service to create the zone; terminating the service in
  the portal removes it. Administrators can also attach zones directly.
- **Change** – create / update / delete of one record set (name + type → TTL and values).
  A manager's change is sent to the name server immediately. A member's change is a *request* that a
  manager approves (and thereby applies) or rejects. Every change is kept as an audit trail.
- **DynDNS token** – created by a manager for one host name; a device uses it to update that host's
  A/AAAA record without signing in.
- **Administrator** – a token carrying `PORTAL_ADMIN_SCOPE` (or a holder of `ADMIN_ENTITLEMENT`, or
  a subject in `ADMIN_SUBS`): manages shared zones, attaches custom zones, is manager everywhere.
  Administrators also see zones whose portal project no longer exists, so they can release them.

| | member | manager | admin |
|---|---|---|---|
| View records, request changes, cancel own requests | ✓ | ✓ | ✓ |
| Change records directly, approve / reject requests | | ✓ | ✓ |
| DynDNS tokens; ask for a zone to order in the portal | | ✓ | ✓ |
| See and edit the nsupdate configuration of the project's custom zones | | ✓ | ✓ |
| Manage shared zones; attach zones without an order; remove any zone | | | ✓ |

## Signing in

There is no login here. Users sign in to the portal, and the portal calls this API with their
access token: `Authorization: Bearer <access token>`. The token is checked by introspection
(RFC 7662) with this service's own OIDC client, the user's name and entitlements are read from the
provider's userinfo endpoint, and their projects and roles from the portal's
`GET /me/projects/`. All three answers are cached for a short while (under a hash of the token).

Set `OIDC_ALLOWED_CLIENT_IDS` to the portal's client id: without it a token issued for any other
service of the provider is accepted too.

## Run it locally

```bash
docker compose -f dev/compose.yaml up --build
```

Starts the API on http://localhost:8080 (interactive documentation at `/docs`), a stand-in for the
identity provider and the portal (`dev/portal-stub/app.py`: users, projects and teams), and a
throwaway BIND serving `dev.test`. A user's name is their access token:

```bash
curl -H "Authorization: Bearer alice" http://localhost:8080/api/projects
```

`admin` is an administrator, `alice` owns the team project 10, `bob` is its member, `carol` is on
no team. As `admin`, add `dev.test` as a shared zone (`POST /api/admin/shared-zones`: server `bind`,
key `dns-manager-dev`, secret from `dev/bind/named.conf`). The zone `noaxfr.test` refuses zone
transfers and shows the partial-listing fallback.

Without Docker:

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]'
cp ../.env.example .env   # fill in
.venv/bin/uvicorn app.main:app --reload
```

Tests (the identity provider and the portal are faked in `backend/tests/conftest.py`):

```bash
cd backend && .venv/bin/python -m pytest
```

`python -m tests.integration_bind <host> <port>` checks the nsupdate backend against the dev BIND.

## Configuration

Environment variables, see [.env.example](.env.example). Required: `ENCRYPTION_KEY`, `OIDC_ISSUER`,
`OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` (a client allowed to introspect tokens) and `PORTAL_API_URL`.
Set `PUBLIC_URL` to the address devices reach the service at, so that the portal can show users
where to send DynDNS updates, and `PROVISIONER_SECRET` to take orders from the portal.

The image listens on port 8000, runs as UID 1000 and stores SQLite in the `/data` volume; set
`DATABASE_URL` for PostgreSQL. Tables are created at startup; there are no migrations yet, so a
schema change (new columns) needs a fresh database or a manual `ALTER TABLE`. New tables are created
by a restart.

### Orders

The portal sells zones as a service type of its catalogue whose provisioner is this service:

1. In the portal (Django admin) create a *Provisioner* with the URL
   `http://<this service>/provisioner/commands` and a secret, set the same secret here as
   `PROVISIONER_SECRET`, and make it the provisioner of the *DNS* service type.
2. The order wizard calls `POST /api/projects/{id}/zone-requests` with the user's token and places
   the order with the parameters `zone` (the name) and `request` (the request's id).
3. When the order is approved the portal POSTs a `provision` command, signed with the secret
   (`X-Einfra-Signature: t=<unix time>,v1=<HMAC-SHA256 hex of "<t>.<body>">`). The command is
   answered at once and carried out afterwards; the outcome goes to the portal's
   `POST /service-instances/{id}/driver-events/` (`provision_succeeded` with the zone name as
   `external_id`, or `provision_failed` with a reason). `terminate` removes the zone, deleting a
   sub-zone's records first. A command delivered again is answered from the record, not redone.

A request whose order is never approved expires after `ZONE_REQUEST_DAYS` (30) and frees the name.
The endpoint is not under `/api`, so the portal UI's proxy cannot reach it, and it is off without
the secret.

### Name server side

The TSIG key needs `allow-update` (or an `update-policy`) for the zone. If it is also allowed in
`allow-transfer`, the UI lists the whole zone; otherwise it lists only records written through this
service. For shared zones allow the transfer: without it the service cannot tell whether a new
sub-zone already has records, and releasing one only removes the records it wrote itself. See `dev/bind/named.conf` for a minimal BIND example. All traffic to the name server uses TCP.

## API

Interactive documentation is served at `/docs`. Every request carries the user's access token.

| | |
|---|---|
| `GET /api/me` | the caller |
| `GET /api/projects`, `GET /api/projects/{id}` | the caller's portal projects with their role and zones here |
| `POST /api/projects/{id}/zone-requests`, `DELETE /api/zone-requests/{id}` | ask for a zone to order in the portal, or give it back (managers) |
| `POST /api/projects/{id}/subzones`, `POST /api/projects/{id}/zones` | attach a sub-zone or a custom zone without an order (administrators) |
| `PUT/DELETE /api/zones/{id}`, `POST /api/zones/{id}/check` | zones and their backend configuration |
| `GET /api/shared-zones`, `GET /api/shared-zones/{id}/availability` | shared zones the caller may use |
| `GET/POST /api/admin/shared-zones`, `PUT/DELETE /api/admin/shared-zones/{id}` | shared zone administration |
| `GET /api/zones/{id}/records` | read records |
| `POST /api/zones/{id}/changes` | create / update / delete a record (applied or queued by role) |
| `GET /api/projects/{id}/changes`, `POST /api/changes/{id}/approve\|reject\|cancel` | requests and history |
| `GET/POST /api/zones/{id}/dyndns-tokens`, `DELETE /api/dyndns-tokens/{id}` | DynDNS tokens |
| `GET /nic/update` (alias `/api/dyndns/update`) | DynDNS update |
| `POST /provisioner/commands` | commands of the portal for approved orders (signed, see [Orders](#orders)) |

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
the UI is currently written for nsupdate.

## Layout

```
backend/app      API: routers/, dns/ (backends and record validation), auth.py (roles),
                 tokens.py (access tokens), portal.py (portal client), models.py
backend/tests    unit tests (in-memory backend, fake identity provider and portal) and the BIND integration script
dev/             compose stack: portal and identity provider stub, BIND test server
deploy/helm      Helm chart for Kubernetes (see deploy/helm/dns-manager/README.md)
frontend/        the former standalone UI: no longer built or served, and it does not work against
                 this API. Kept as the source for the UI in the portal; remove it once that is done.
```
