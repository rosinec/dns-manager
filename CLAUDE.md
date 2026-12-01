# DNS Manager

See README.md for concepts, layout and commands.

- Backend tests: `cd backend && .venv/bin/python -m pytest`. Role and approval rules live in
  `backend/app/auth.py` and `backend/app/routers/`; every new endpoint needs a role check and a test.
- Zone secrets (TSIG keys) must never appear in API responses or logs.
- There is no Node/Bun on the dev Mac: build and typecheck the UI through Docker
  (`docker compose -f dev/compose.yaml build app`).

## UI

All UI is built from `@e-infra/design-system`. Before writing UI code, read the skill block in
https://github.com/CERIT-SC/design-system/blob/main/docs/getting-started/AI-agents-manual.mdx
(component inventory, allowed `variant`/`size` values, tokens, layouts). In short: import only
components that exist there, use token classes (`bg-surface`, `text-text-muted`, `bg-success-100` …)
written as literal strings, never raw colours or `dark:` overrides, wrap page bodies in `Content`,
use `asChild` + router `Link` for internal navigation.
