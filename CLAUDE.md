# DNS Manager

See README.md for concepts, layout and commands.

- This is an API only. Projects, teams and roles live in the my.e-infra.cz portal
  (`../my-einfra-cz-backend`, `GET /me/projects/`); do not add project or team data here. Callers
  sign in with a Bearer access token (`backend/app/tokens.py`), roles are asked from the portal
  (`backend/app/portal.py`, `backend/app/auth.py`).
- Backend tests: `cd backend && .venv/bin/python -m pytest`. Role rules live in
  `backend/app/auth.py` (`get_project` / `get_zone`: `manager=` for manager-only, `write=` for
  anything an expired project must refuse); every new endpoint needs a role check and a test.
- Zone secrets (TSIG keys) and access tokens must never appear in API responses or logs.
- Users get zones by ordering the portal's DNS service: the wizard creates a zone request
  (`backend/app/zone_requests.py`, `request_zone` in `routers/projects.py`), the portal's signed
  commands turn it into a zone or remove it (`routers/provisioner.py`, tested through
  `order_zone`/`send_command` in `tests/conftest.py`). Creating a zone directly is for
  administrators only. Schema changes: add tables, do not alter existing ones (no migrations).
- `frontend/` is the former standalone UI, kept only as the source for the UI being moved into the
  portal (`../my-einfra-cz-ui`). It is not built or served and does not match the API any more.
- The portal generates its client from the OpenAPI schema (`../my-einfra-cz-ui/dns-open-api.json`).
  Operation ids are the handler names, so name handlers for what they do (`list_shared_zones`,
  not `list`), keep them unique, give every endpoint a `response_model`, and refresh that file
  after changing the API.
- There is no Node/Bun on the dev Mac.
