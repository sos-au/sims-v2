# Plan 12 Site Foundation QA

Target SHA: `65f0fd5`
QA disposition: `PASS` for Package 1 foundation slice; `FAIL` for Plan 12 overall
Plan disposition: remain in `docs/exec-plans/active/`

## Scope

Reviewed centre parent/satellite topology, configured timezone, effective role
placement validity/revocation, parent-to-satellite inheritance, migration
upgrade/downgrade and API/frontend contract changes.

## Validation

- Backend full suite, site-scope migration tests, Ruff, format and mypy: PASS.
- Frontend lint, typecheck, tests and format: PASS.
- API contract, documentation and Compose configuration: PASS.
- Independent review of corrected target: no remaining findings for Package 1.

## Findings

- `P1` `docs/exec-plans/active/12-schema-foundation-and-reconciliation.md:107-152`:
  operational placement for profile/attendance records, UTC instant migration,
  cross-cutting integrity revisions, owner-plan handoffs and reconciliation are
  not complete.
- `P1` `docs/exec-plans/active/12-schema-foundation-and-reconciliation.md:181-187`:
  retained MySQL migration/runtime/restore evidence is absent.
- `P2` `apps/backend/app/services/auth.py:105-128`: inherited scope currently
  covers direct parent children only; explicit deny/narrower placement policy and
  deeper topology remain later package work.

## Decision

Package 1 foundation is merged and verified. Do not move Plan 12 to `completed/`
until domain placement, UTC, integrity, reconciliation and database-profile gates
pass.
