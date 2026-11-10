# Canonical card ID and card lifecycle

Status: Approved
Owner: Lead developer
Approvers: Product, Centre Operations, Security, QA
Date: 2026-11-08
Authority/spec: [Decision 040](../../decisions/040-canonical-card-id-and-card-lifecycle.md),
[Spec 05](../../product-specs/05-documents-certificates-id-cards.md)
Scope label: enhancement
Approval evidence: Owner approved the design on 2026-11-08.
Supersedes: none
Superseded by: none
Feature branch: `feat/canonical-card-id`

## Purpose

Give every sevadar one permanent card ID when the profile is made, keep one stored
value for each card fact, and let operators print, reprint, reset, revoke, reinstate
and replace a card with a plain history on the profile. Each task is a separate
permission.

## Progress

Each line gives the task, its outcome and its commits on `feat/canonical-card-id`.

- [x] Task 1: Decision 040 accepted; Spec 05 updated (`3a86bac8..83d5510f`).
- [x] Task 2: permissions: new codes, role grants, `qr_credential.write` deleted
  (`5e572abc..e3c38d19`).
- [x] Task 3: `sevadar.card_id` and its generator in every create path
  (`e3c38d19..f16df588`).
- [x] Task 4: a Not printed card row with every profile; "Issue ID card" removed
  (`f16df588..a5b3525a`).
- [x] Task 5: every screen, export and report reads `sevadar.card_id`
  (`a5b3525a..0190af78`).
- [x] Task 6: old card ID storage removed (`simsv1_card_id`, `id_card.card_code`,
  alias rows) (`0190af78..a4baa642`).
- [x] Task 7: QR value column renamed to `id_qr_code` (`a4baa642..05678572`).
- [x] Task 8: v1 QR codes reprinted as they are (`05678572..0e58232f`).
- [x] Task 8b: migration 0143 made SQLite only, on the owner's scope ruling
  (`a83e1ebd..f2280359`).
- [x] Task 9: card statuses and "Mark printed" with format and reprint reason
  (`0e58232f..a83e1ebd`).
- [x] Task 9b: plain, complete refusal messages in the card and QR workflows
  (`f2280359..7b1eb97b`).
- [x] Task 10: QR reset with a reason, and undo with confirmation
  (`7b1eb97b..fdc678cb`).
- [x] Task 11: revoke, reinstate and "Issue new card"; old routes deleted
  (`fdc678cb..40c14fb8`).
- [x] Task 12: scan messages for revoked and replaced codes (`40c14fb8..5bb86634`).
- [x] Task 13: card history endpoint with the reset and undo reasons
  (`5bb86634..860ac0a1`).
- [x] Task 14: API contract and frontend API client (`860ac0a1..a73fe781`).
- [x] Task 15: profile ID and QR section (`a73fe781..5297b816`).
- [x] Task 16a: download format and reprint flag on card rows (`5297b816..bc81d303`).
- [x] Task 16b: written-month dates restored (`bc81d303..5f5328b2`).
- [x] Task 16c: server dates and exports in the database centre's zone
  (`5f5328b2..5703439c`).
- [x] Task 16d: screens in the database centre's zone (`5703439c..9acc0e9a`).
- [x] Task 16: ID Cards screen; `/id-cards/print` removed (`9acc0e9a..4ba97259`).
- [x] Task 17: register entry page and scan message (`4ba97259..4c819e64`).
- [x] Final whole-branch review (2026-11-09): ready with fixes; 8 important and 9
  minor findings, 6 parked items to fix now.
- [x] Final fix wave (`4c819e64..3843eb89`): every finding fixed, plus owner
  ruling 56. See Final Evidence.
- [x] Final re-review (2026-11-09): all 24 items addressed; residual fixes N1-N3 and
  owner ruling 58 (`3843eb89..` branch head).
- [x] Task 22: card comments for one card or many (owner, 2026-11-09).
- [x] Task 23: ID card CSV export removed (owner, 2026-11-09); migration 0143 deletes
  the `id_cards.export` permission.
- [x] Task 19: the ID Cards list shows one row per Active sevadar by default (the live
  card, or the newest card when none is live); choosing statuses lists every matching
  record for a deep dive. The selection bar has two groups: Print (Print as PDF, Print
  for Badgy) and Change status (Mark printed, Given to sevadar, Revoke card). Handover
  reads "Given to sevadar" and needs no reason in bulk (`a589c031..32957c17`).
- [x] Task 20: the activity log shows plain labels for actions, entities, sources,
  fields and values, local times, and a reference (card ID, sevadar name and
  reference) instead of "Reference unavailable"; the source API reads "SIMS app";
  free text stays as stored (`32957c17..b0e2a1dd`).
- [x] Task 21: the profile ID section is the single place for a card. It shows the
  card front and back from the PDF layout, a coloured status tag, a greyed card when
  not in use, the QR code covered until "Show QR code", Last used, Collected by,
  comments and the single-card steps (Mark printed, Given to sevadar, Revoke card).
  The separate card page is removed, with no redirect. Server-written reasons and step
  rules replace text that was copied into the frontend (`b0e2a1dd..6fc6cd3e`).
- [x] Tasks 22 and 23: card comments for one card or many; ID card CSV export removed
  (`6fc6cd3e..8d0ae63a`). Fix round: bulk 404 says nothing changed, comments of 2000
  characters are stored, success text needs no name, and the grant-loss note is in
  Recovery.
- [x] Final gate 2 (QA, 8d0ae63a): backend 1963 passed, contract and docs checks,
  frontend lint, format, typecheck, tests and build, Docker build and harness 24 of 24
  passed. The old ID card CSV route returns 404 or 405.
- [x] Export fix (`400e4941`): every CSV export uses plain words. Code values go
  through one shared label function. Header lines read "# Classification", "# Rows in
  file" and "# Total rows". Headings carry no underscores, and the Filters line has no
  duplicates. The attendance register shows the card ID linked to the scanned code, or
  "Manual entry".
- [x] Task 24: card view and action layout polish (`400e4941..86074889`). The card
  view is about half its first size, with rounded corners and a shadow. "Show QR code"
  sits inside the QR box and a transition replaces the cover with the code. A shown
  code is never covered. Profile card actions sit on one aligned grid. Also fixed: the
  waitlist table at 1440 px, the revoked flag in red, check-in refusal spacing, the
  phone table scroll cue, the card ID in Card details, 13 px controls, "Last used: not
  yet", and the open tab kept in view on phones. A finish review found six must-fix
  items; all are fixed.
- [ ] Full delivery gate (Docker build, browser harness, npm audit), push and pull
  request. Repeat the backend suite with `-n auto` first: one run showed a flaky legacy
  mapping test that did not repeat in three runs.

Tick a checkpoint only when its evidence exists.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-11-08 | One migration, `0143_canonical_card_id`, is built up across the tasks. | It stays unpublished until the single push, so one revision is safe. | Each task that changes a table extends `upgrade()` and `downgrade()`. |
| 2026-11-08 | Group A sevadars keep an empty card ID. | The Melbourne data fix is a separate local task outside the repository. | The lead asks the owner before touching that database. |
| 2026-11-08 | SQLite is the only database in scope. | Owner ruling: the current deployment is SQLite. | No MySQL code, branches or tests in this change (Task 8b). |
| 2026-11-08 | Every refusal follows one message standard and the screens show it word for word. | Owner: messages must say what failed, why and how to fix it, with no internal words. | Task 9b and later tasks; Decision 040 ruling 21a. |
| 2026-11-08 | Reinstate and "Issue new card" need an Active sevadar; revoke works in any status. Reinstate needs the card's own retired code and no other working code; "Issue new card" first turns off any leftover code. | Owner rulings 32, 34, 35 and 37. | Decision 040 rulings 19 and 20. |
| 2026-11-08 | Buttons the user may use are always shown; a blocked one is greyed and shows the server's reason on click. | Owner ruling 39. | Card rows and history carry the blocked reasons (Decision 040 ruling 21b). |
| 2026-11-08 | Typed reasons go into audit rows; QR codes may appear in audit values but nothing adds them. | Owner rulings 38 and 40 narrow the spec's personal-data anti-goal. | Decision 040 ruling 21c. |
| 2026-11-09 | Written-month dates and the database centre's time zone on every screen and export; readable `# Generated` and `# Filters` export lines; machine data stays ISO/UTC. | Owner rulings 49-53. | Tasks 16b-16d; the full rule is the Decision 013 amendment of 2026-11-09 (owner ruling 58); Decision 040 ruling 21d points to it. |
| 2026-11-09 | Bulk "Given to sevadar" and bulk "Revoke card" stay on the ID Cards screen. | Owner ruling 54: they were removed by mistake. | Restored in Task 16. |
| 2026-11-09 | One final fix wave fixes every review finding. | Owner ruling 55. | Fix commits after `4c819e64`. |
| 2026-11-09 | The profile ID section is the single card place; the card page and the ID card CSV export are removed; comments work on one card or many. | Owner rulings 68-71. | Tasks 21-23; Decision 040 rulings 28-30. |
| 2026-11-09 | The ID Cards list shows one row per Active sevadar by default; the activity log and every export use plain words. | Owner rulings 62-65 and 73. | Tasks 19-20 and the export fix; Decision 040 rulings 31 and 33. |
| 2026-11-09 | The first print of a card made by a QR reset or "Issue new card" records the reason from that event and does not ask. | Owner ruling 56. | `auto_reprint_reason` on card rows; Decision 040 ruling 13. |
| 2026-11-10 | The card ID migration is renumbered from 0141 to `0143_canonical_card_id` and now follows `0142_restore_seva_triggers`. | develop merged `0141_seva_secondary_roles` (PR #337) and `0142_restore_seva_triggers` (PR #338) before this branch was pushed; merged migration IDs never change, and this one was never published (owner decision). | Databases upgrade 0140, 0141 seva roles, 0142 seva triggers, 0143 card ID in one chain. |

## Non-goals

Moving a sevadar's card on centre change; hosted guests; the Melbourne data fix; the
Decision 027 request workflow; kiosk hardware; removing the legacy migration scripts
(a separate change after this one).

## Context and Contracts

- Rules, permissions, statuses, scan copy and migration steps are in Decision 040.
  This plan holds no rule of its own.
- Migration `0143_canonical_card_id` follows `0142_restore_seva_triggers`.
- Frontend changes are designed and built through the `sims-v2:impeccable` skill.
- Every new route uses a Pydantic request model, a centre-scoped permission check, a
  registered audit action and a `CoverageEntry`.

## Review Focus

1. Two sevadars created at the same moment get different card IDs; a clash returns 409.
2. "Mark printed" on a row a QR reset closed is refused; a bulk mark with one closed
   row records nothing.
3. A second "Undo QR reset" in a row is refused with a clear 409.
4. A revoked or replaced code scanned where the sevadar cannot be resolved gives a
   plain 404, as for an unknown code.
5. The migration on a database where two sevadars share one `simsv1_card_id` leaves
   both empty, logs them and completes.

## Validation

- Backend, in `apps/backend`:
  `PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest -q`, then
  `ruff check .`, `ruff format --check .` and `mypy app`. Expected: no failures.
- Migration: `alembic upgrade head`, `downgrade -1`, `upgrade head` on a temporary
  SQLite file, and `test_schema_integrity.py`.
- Docs: `uv run --no-project python -I scripts/validate_docs.py docs` from the
  repository root. Expected: `PASS: documentation validated at docs`.
- Frontend, in `apps/frontend`: `npm run lint`, `npm run format`,
  `npm run typecheck` and the touched component tests.
- Browser: ID Cards screen, profile ID and QR section (card view, comments and single-card steps), through
  the browser harness.

## Recovery

The upgrade and the downgrade each run in one SQLite transaction, so a failure leaves
the database as it was, with its triggers. The downgrade restores structure and the
values it can (`simsv1_card_id` for v1 rows, `id_card.card_code` from `card_id`). It
deletes only untouched Not printed rows from the upgrade and keeps every used row and
its history. Deleted alias rows are not restored. The previous version works without
them because it calculates the card ID. The downgrade also restores the
`id_cards.export` permission row, but not its role grants: no record of the holders
is kept, so an administrator must grant it again by hand.

## Final Evidence

Local evidence after the final fix wave and the residual fixes from the re-review
(2026-11-09, code head `19df7682`). The delivery gate (Docker build, browser harness,
npm audit, push and pull request) is still open.

- Delivered behaviour: Decision 040 and its amendment log, Spec 05 "Canonical Card ID
  and Card Lifecycle (implemented)".
- Backend, in `apps/backend`:
  `uv run pytest`: 1911 passed, no failures. Migration-marked tests: 264 passed, including
  downgrade after use, the value mapping for the previous version, and upgrade
  again. `ruff check .`: all
  checks passed. `ruff format --check .`: 561 files already formatted. `mypy app`: no
  issues in 518 source files.
- From the repository root: `verify_api_contract.py`: PASS. `validate_schema_refs.py`:
  PASS. `validate_docs.py docs`: PASS.
- Frontend, in `apps/frontend`: `typecheck` clean; `lint` 0 errors and 0 warnings;
  `format` clean; unit tests 122 passed (15 files); component tests 327 passed (53
  files); `build` passed; `contract:check` passed.
- Review: the final whole-branch review found no critical issue. The fix wave fixed
  all 8 important and 9 minor findings and the 6 parked items, except the second guard
  of finding I2: revoking only the card's linked code could leave a SIMS v1 code
  working, so revoke still turns off every working code of the sevadar, and revoke is
  now allowed only from a current status.
- Residual risk: group A sevadars have no card ID until the Melbourne local fix;
  centre moves are out of scope; Alembic records the version just after 0143 commits,
  the same short window as other autocommit-block migrations.
- Follow-up (own PRs after this one):
  - Fold `id_card_batch` and `id_card_batch_item` into `id_card_event` as Downloaded
    records. This is the next PR. The owner approved it.
  - Fix `GET /sevadars/{id}/attendance/today`, which returns 422 on profile loads. QA
    found it. This branch did not cause it; the route last changed on 2026-09-11.
  - Capitalise names on entry forms.
  - Check the 13 px typography floor across the app. The waitlist caller line is 11 px.
  - The app-wide messages PR (shared "Requires permission" text).
  - Remove `migrate_legacy.py` and `migrate_attendance.py`.
  - Hosted guests.
