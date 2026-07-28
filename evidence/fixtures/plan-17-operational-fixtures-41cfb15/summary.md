# Plan 17 Operational Fixture Evidence

Target SHA: `41cfb1506fa57731f862f8612e723d7feec335d5` (main before branch)
Branch: `test/plan-17-operational-fixtures`
Date: 2026-07-29

## Scope

- Add reviewed synthetic operational fixture JSON.
- Extend the demo seed command to create operational members, families, sevadars,
  seva, waitlist and rotation rows.
- Include satellite centres HBA/LST under MEL and DRW under SYD in the generated QA
  database.
- Enforce expected row counts in the QA fixture manifest builder.

## First Red

- Command: `uv run --locked --env-file .env.test pytest app/tests/test_fixtures.py -q`
- Baseline result before seeder support: 3 failures. Missing `demo_expected_counts`,
  no operational `Member` rows, and missing operational payload validator.

## Handoff

- Reviewed seed command: `uv run --locked python -m app.cli seed demo` after
  `uv run --locked alembic upgrade head` on a disposable SQLite database.
- Reviewed manifest command: `python scripts/build_qa_fixture.py --database <db>
  --output <zip> --manifest <manifest> --publication-envelope <envelope>
  --tested-sha <sha> --trust-class UNTRUSTED-UNMERGED --artifact-name <name>`.
- Plan 18 Package 4 may consume this seed command and manifest. Plan 17 retains
  fixture source ownership.

## Row Counts

- `centre`: 5, including `MEL`, `SYD`, `HBA`, `LST`, `DRW`.
- `member`: 9.
- `member_address`: 9, `family`: 2, `family_member`: 4.
- `sevadar`: 4, `sevadar_availability`: 7.
- `event_type`: 1, `seva_area`: 4, `event`: 4, `seva`: 4.
- `waitlist_type`: 1, `waitlist_entry`: 3, `waitlist_contact_attempt`: 2.
- `rotation_cycle`: 1, `rotation_proposal`: 3.
- `user`: 2, `user_centre_role`: 4, `identity_account`: 2,
  `local_credential`: 2, `dev_fixture_marker`: 1.

## Verification

- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `uv run --locked mypy app`: PASS.
- `uv run --locked --env-file .env.test pytest app/tests/test_fixtures.py -q`: PASS,
  8 tests.
- `uv run --locked --env-file .env.test pytest --strict-config --strict-markers`:
  PASS, 42 tests. Existing deprecation warnings remain visible.
- Migrated disposable SQLite build, `seed reference`, `seed demo`, QA fixture package
  and verifier: PASS.
- `python -m py_compile scripts/build_qa_fixture.py scripts/verify_qa_fixture.py`:
  PASS.
- `python scripts/validate_docs.py docs`: PASS.
- `git diff --check`: PASS.
