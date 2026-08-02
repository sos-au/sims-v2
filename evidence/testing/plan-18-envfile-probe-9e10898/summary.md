# Plan 18 Environment File Probe Evidence

Target SHA: `1989d622f1e9c3c1b702543f675bc91b6901c3eb`
Recorded: 2026-08-02
Disposition: `.env.test` import-order probe PASS; Plan 18 remains active.

## Scope

The runtime test launches `uv run --locked --env-file .env.test` and imports the
database engine only after the environment file loads. It checks both `DB_URL` and
the resolved engine path, without opening a database connection.

## Verification

- `uv run --locked --env-file .env.test pytest app/tests/test_test_isolation.py -q`: PASS, 25 tests.
- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `uv run --locked mypy app`: PASS.
- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 117 tests, 60.85% coverage.

## Residual Risk

Concurrent test-database collision behaviour remains untested. Plan 18 mutation,
coverage, supply-chain, CI release-gate and independent-QA work remains open.
