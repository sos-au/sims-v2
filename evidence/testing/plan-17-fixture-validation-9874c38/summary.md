# Plan 17 Fixture Validation Evidence

Target SHA: `37304a6c3ea2ae084a9acb429ee15b361c87a9c4` (PR #41 head)
Merged main SHA: `9ad6e0ceaa69c13d4fb7f790b0d845269bdaa08c`
Recorded: 2026-08-02
Disposition: fixture validation PASS; Plan 17 remains open for smoke, scope and release gates

## Added Failure Probes

- Missing operational fixture source fails with `FileNotFoundError`.
- Mismatched operational `expected_counts` fails validation.
- Existing seeded member rows are restored on reseed with stable deterministic IDs.
- Existing contact-safety, duplicate-key, orphan-reference, production-marker and
  idempotence tests remain active.

## Verification

- `uv run --locked --env-file .env.test pytest app/tests/test_fixtures.py -q`: PASS,
  11 tests.
- `uv run --locked --env-file .env.test pytest`: PASS, 97 tests.
- `uv run --locked ruff check app/tests/test_fixtures.py`: PASS.
- `uv run --locked ruff format --check app/tests/test_fixtures.py`: PASS.
- `uv run --locked mypy app`: PASS.
- `python scripts/validate_docs.py docs`: PASS.
- `git diff --check`: PASS.

## Residual Risk

Plan 17 still needs current-SHA browser smoke, parent/satellite scope evidence,
current archive/manifest/publication-envelope digests, privacy review, Plan 14
release acknowledgement, a signed release-candidate fixture, workflow smoke,
and independent QA rerun before completion.
