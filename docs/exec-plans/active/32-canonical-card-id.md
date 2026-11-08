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

- [x] Decision 040 accepted; Spec 05 updated.
- [ ] Permissions: new codes, role grants, `qr_credential.write` deleted.
- [ ] `sevadar.card_id` and its generator in every create path.
- [ ] A Not printed card row with every profile; "Issue ID card" removed.
- [ ] Every screen, export and report reads `sevadar.card_id`.
- [ ] Old card ID storage removed (`simsv1_card_id`, `id_card.card_code`, alias rows).
- [ ] QR value column renamed to `id_qr_code`.
- [ ] v1 QR codes reprinted as they are.
- [ ] Card statuses and "Mark printed" with format and reprint reason.
- [ ] QR reset with a reason, and undo with confirmation.
- [ ] Revoke, reinstate and "Issue new card"; old routes deleted.
- [ ] Scan messages for revoked and replaced codes.
- [ ] Card history endpoint.
- [ ] API contract and frontend API client.
- [ ] Profile ID and QR section.
- [ ] ID Cards screen; `/id-cards/print` removed.
- [ ] Register entry page and scan message.
- [ ] Final review, full local gate and delivery.

Update each checkpoint. Unchecked till evidence exist.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-11-08 | One migration, `0141_canonical_card_id`, is built up across the tasks. | It stays unpublished until the single push, so one revision is safe. | Each task that changes a table extends `upgrade()` and `downgrade()`. |
| 2026-11-08 | Group A sevadars keep an empty card ID. | The Melbourne data fix is a separate local task outside the repository. | The lead asks the owner before touching that database. |

## Non-goals

Moving a sevadar's card on centre change; hosted guests; the Melbourne data fix; the
Decision 027 request workflow; kiosk hardware; removing the legacy migration scripts
(a separate change after this one).

## Context and Contracts

- Rules, permissions, statuses, scan copy and migration steps are in Decision 040.
  This plan holds no rule of its own.
- Migration `0141_canonical_card_id` follows `0140_comms_management`.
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
- Browser: ID Cards screen, profile ID and QR section and register entry page, through
  the browser harness.

## Recovery

The downgrade restores structure and the values it can (`simsv1_card_id` for v1 rows,
`id_card.card_code` from `card_id`). Deleted alias rows are not restored. The previous
version works without them because it calculates the card ID.

## Final Evidence

Not started. To be completed at handoff with delivered behaviour, the exact commands
and results, QA disposition, residual risk, any skipped checks and follow-up work.
