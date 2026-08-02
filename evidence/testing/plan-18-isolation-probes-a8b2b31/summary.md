# Plan 18 Isolation Probe Evidence

Target SHA: `a8b2b3144bfd5dfc6800dc68267a8871e5494f31` (main)
Pull request: #42
Recorded: 2026-08-02
Disposition: backend isolation probes PASS; Plan 18 remains open for quality-gate,
approval and independent-QA work.

## Scope

- Test database verification rejects development, unsafe, non-SQLite, directory and
  arbitrary persistent paths while accepting documented project/temp paths.
- Import-time `DB_URL` configuration and migration environment restoration are tested.
- Migrated fixture cleanup removes database, WAL, SHM and journal files after a
  failed child test.
- Configured xfail and skip policies fail in isolated child pytest runs.
- Runtime harness probes use the `runtime` marker; migrated database probes use the
  `integration` marker.

## Verification

- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `uv run --locked mypy app`: PASS.
- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 116 tests, 60.85% coverage.
- Hosted Application CI run `30725770120`: backend, frontend, browser-runtime and repository jobs PASS.
- Independent review of PR #42 at head
  `4e93e8a888180b5a2c289640bf6d28aeead5883d`: no findings.

## Residual Risk

Subprocess probes do not exercise `.env.test` loading directly. Concurrent test-database
collision behaviour remains untested. Mutation exception approval, coverage ratchets,
full CI quality gates, supply-chain controls and final independent QA remain open.
