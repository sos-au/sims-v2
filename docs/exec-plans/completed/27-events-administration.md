# Events administration

Status: Completed
Owner: Lead developer
Approvers: Product, Centre Operations, Security, QA
Authority: [Spec 06](../../product-specs/06-events-seva-taxonomy-assignments.md), [Decision 019](../../decisions/019-schema-foundation-before-production.md), [parity register](../../parity/v1-v2-register.md)
Approval evidence: User directed continuation of PAR-010 implementation on 2026-08-06.
Feature branch: `feat/par-010-events`

## Purpose

Close PAR-010 by giving authorised centre operators one place to create, schedule,
edit and deactivate events. Existing attendance, allocation and seva consumers keep
using the same active-event selector and remain centre-scoped.

## Scope

- Add centre-scoped `event.read` and `event.write` permissions.
- Add typed event list/create/update API with active-by-default reads and soft deactivation.
- Validate event type, centre ownership and inclusive start/end dates at the API boundary.
- Record event create/update audit evidence in the canonical registry.
- Add responsive `/settings/events` administration UI with current-centre context,
  schedule fields, inactive history and read-only permission behaviour.
- Regenerate OpenAPI artefacts and add backend authorization, validation, isolation and
  audit tests.

## Non-goals

- Event recurrence, time-of-day, attendance capture or assignment workflow changes.
- Event type CRUD; event types remain seeded reference data.
- Hard deletion of events with historical attendance or seva relationships.

## Progress

- [x] Authority and existing event consumers inspected.
- [x] Isolated feature worktree created from `origin/main`.
- [x] First-red focused backend test captured: initial `POST /api/v1/events` returned 405.
- [x] API, permission migration, audit registry and contracts implemented.
- [x] Frontend page, navigation and focused tests implemented.
- [x] Full local QA and independent diff review complete.
- [x] PR, merge, post-merge CI and branch cleanup complete.

## Decision log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-06 | Use `event.read`/`event.write` and soft deactivation | Event data is centre-scoped and must remain readable in history | Centre admins can manage assigned centres; historical rows are not deleted |
| 2026-08-06 | Keep `GET /api/v1/events` path and active default | Attendance and allocation already consume this contract | Existing consumers need no route change; admin reads opt into inactive rows |

## Validation

- `uv run --env-file .env.test pytest app/tests/test_events.py -q`
- `uv run --env-file .env.test alembic upgrade head`
- Backend Ruff, mypy, full pytest and API contract verification.
- Frontend contract check, ESLint, TypeScript, tests, Prettier and build.
- Review generated contracts and two-centre permission isolation before push.

## Final evidence

- Feature commit: `3923ae2`.
- Pull request: [#109](https://github.com/sos-au/sims-v2/pull/109), merged with merge commit `946dc0e`.
- Pre-merge hosted checks: backend, frontend, repository and browser-runtime passed.
- Post-merge hosted run `31098387825`: all four jobs passed, including browser runtime.
- Local backend suite: `367 passed`; frontend tests, lint, typecheck, formatting, contract
  check and production build passed.
- Primary `main` matches `origin/main`; merged feature branch and worktree removed.

## Recovery

Permission seeding is additive. Route removal leaves existing events and consumers
intact. If UI validation fails, unmount `/settings/events` without changing event rows.
