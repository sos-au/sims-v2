# Plan 13 Tour Cycle Foundation Evidence

Target SHA: `3eac7e1221cdb717fa19bc491fec0731b3a3e897`
Recorded: 2026-08-02
Disposition: Package 1 cycle foundation slice PASS; Plan 13 remains active.

## First Red

Repository inventory found no Tour cycle model, migration, route, permission or
regression test. Google Form and Excel remained outside SIMS authority.

## Scope

- Bind user-approved Spec 21, Decision 024 and Spec 09 defaults before implementation.
- Add centre-scoped annual `tour_cycle` configuration with EOI and attendance cut-off
  instants.
- Require timezone-aware cycle input and store normalised UTC values.
- Add database uniqueness, year, window and lifecycle-state checks.
- Add `tour.read` and `tour.manage` permissions with centre-specific enforcement.
- Add create, list and read cycle endpoints.
- Add only the approved first transition, `DRAFT -> OPEN`, with CAS protection and
  bounded audit reason. Freeze/source checks remain later package work.
- Generate and verify API contract artefacts.

## Verification

- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 124 tests, 62.05% coverage.
- `uv run --locked ruff check app`: PASS.
- `uv run --locked ruff format --check app`: PASS.
- `uv run --locked mypy app`: PASS.
- `npm test`: PASS, 3 test files, 5 tests.
- `npm run typecheck`: PASS.
- `npm run contract:check`: PASS.
- `npm run format`: PASS.
- `npm run lint`: PASS, 0 errors; two existing coverage-report warnings.
- `uv run --project apps/backend --locked python scripts/verify_api_contract.py`: PASS.
- `uv run --project apps/backend --locked python scripts/validate_docs.py docs`: PASS.

## Residual Risk

Signed bundle capture, source revisions, immutable EOI rows, reconciliation,
snapshot freeze, eligibility, capacity, allocation, Excel exchange, Prashad and
retention remain unimplemented. Plan 13 remains active and must not move to
`docs/exec-plans/completed/`.
