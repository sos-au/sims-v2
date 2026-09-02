# Task 5: Deterministic duplicate matching and review

## Scope

Implemented deterministic duplicate matching, threshold configuration, authoritative Sangat and Sevadar review paths, review persistence, audit registration, and the Sangat duplicate-review dialog/API.

Scores are integer values from 0 to 100. Matching searches non-deleted Sangat people across all centres and all Sangat statuses. Strong contact signals alone never produce a high match: high requires a matching name signal and a matching mobile or email. Name matching is token-aware and evaluates deterministic Soundex, Metaphone and Double Metaphone keys after normalisation. Suburb and emergency-contact signals are included in the score and candidate response.

## TDD evidence

### RED

Added synthetic matching and review tests before the production interfaces existed.

Command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py -q
```

Result:

```text
ImportError: cannot import name 'DuplicateScore' from app.services.sangat_identity
ModuleNotFoundError: No module named 'app.services.duplicate_matching'
```

This was the expected missing-interface failure. The synthetic fixtures use only non-personal names and identifiers.

### GREEN

Matching and persistence tests:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py -q
```

Result:

```text
8 passed
```

Required frontend command:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result:

```text
Unit: 8 test files passed, 39 tests passed
Component: 2 test files passed, 4 tests passed
```

The npm wrapper reports argument-forwarding warnings for `--run`; the requested Vitest files passed.

Focused backend command from the brief:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_route_authz.py -q
```

Result: the two Task 5 files passed. The existing route-authorisation file has unrelated failures from earlier centre/catalogue contract changes: old fixtures create centres without the now-required hierarchy role and create Seva Areas without `parent_centre_id`. No unrelated fixes were made.

Additional checks:

```text
cd apps/backend
uv run python ../../scripts/verify_api_contract.py --write
uv run python ../../scripts/verify_api_contract.py
```

Result:

```text
PASS: API contract artefacts are current
PASS: API contract artefacts are current
```

```text
cd apps/frontend
npm run contract:generate
npm run contract:check
```

Result: both commands passed.

```text
cd apps/backend
APP_ENV=development uv run alembic heads
APP_ENV=development uv run python -c 'from app.services.audit_registry import require_action, covered_action_codes; require_action("duplicate_review.record"); require_action("duplicate_match_threshold.update"); print("audit actions registered", {"duplicate_review.record", "duplicate_match_threshold.update"} <= covered_action_codes())'
```

Result:

```text
0117_duplicate_review (head)
audit actions registered True
```

The first migration-head attempt without `APP_ENV=development` failed because the local settings rejected the development secret; the corrected command passed.

## Changes

### Backend

- Added `normalise_match_value`, `DuplicateScore`, phonetic/token-aware matching, bounded candidate search, complete comparison payloads, and review persistence in `app/services/sangat_identity.py`.
- Candidate search now covers all centres, all statuses, and non-deleted Sangat records. Candidate result limits remain bounded.
- Added threshold service with global default `80`, integer validation, centre override precedence, and global/centre read/update route contracts.
- Added `SystemSetting` and `DuplicateReview` models.
- Added migration `0117_duplicate_review` for the centre override, global setting, and review table.
- Registered duplicate review and threshold audit actions. Review audit values contain the action only, not personal comparison values.
- Added duplicate matching routes for candidate preview, threshold reads/updates, and review persistence.
- Extended Sangat and Sevadar create flows with live candidate comparison, threshold checks, authoritative selected-candidate score rechecks, separate-person decisions, and review persistence.
- Added detailed comparison fields to the existing Sangat candidate response.
- Registered models in SQLModel metadata and Alembic imports.
- Regenerated OpenAPI JSON and TypeScript artefacts.

### Frontend

- Added `duplicate-matching-api.ts` with typed candidate and review contracts, request functions, and React Query hooks.
- Added `DuplicateReviewDialog` with name, centre, mobile, email, suburb, emergency contacts, score, separate confirmation, existing-person review, per-field choices, per-contact choices, and conflict display.
- Connected the Sangat create page to duplicate review responses and authoritative review submission.
- Added focused API and dialog tests.

## Files

- `apps/backend/app/alembic/env.py`
- `apps/backend/app/alembic/versions/0117_duplicate_review.py`
- `apps/backend/app/api/main.py`
- `apps/backend/app/api/routes/duplicate_matching.py`
- `apps/backend/app/api/routes/sangat.py`
- `apps/backend/app/api/routes/sevadars.py`
- `apps/backend/app/models/__init__.py`
- `apps/backend/app/models/centre.py`
- `apps/backend/app/models/duplicate_review.py`
- `apps/backend/app/models/system_setting.py`
- `apps/backend/app/services/audit_registry.py`
- `apps/backend/app/services/audit_service.py`
- `apps/backend/app/services/duplicate_matching.py`
- `apps/backend/app/services/sangat_identity.py`
- `apps/backend/app/tests/test_duplicate_review.py`
- `apps/backend/app/tests/test_sangat_identity_matching.py`
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`
- `apps/frontend/src/components/sangat/duplicate-review-dialog.test.tsx`
- `apps/frontend/src/components/sangat/duplicate-review-dialog.tsx`
- `apps/frontend/src/lib/duplicate-matching-api.test.tsx`
- `apps/frontend/src/lib/duplicate-matching-api.ts`
- `packages/api-contracts/openapi.json`
- `packages/api-contracts/openapi-types.ts`

## Self-review

- Matching uses integer scores and explicit reason codes, never probabilities.
- Exact mobile/email can score strongly but cannot be high without a name signal.
- Synthetic phonetic coverage demonstrates the approved spelling variant and false-positive guard without legacy personal data.
- Candidate discovery has no centre filter in the identity service and excludes only deleted Sangat rows.
- Threshold values are validated at both Pydantic and service/route boundaries; centre override takes precedence over the global setting.
- Final create and registration paths rerun matching and reject a missing candidate or changed score with `DUPLICATE_CANDIDATE_CHANGED`.
- Use-existing updates only fields explicitly selected as `USE_SUBMITTED`; unchanged fields remain untouched.
- Review rows retain candidate IDs, score, action, field decisions, operator and timestamps. Candidate/result IDs are not foreign keys so detail can be removed safely during later person deletion.
- Audit review events store only non-personal action metadata.
- No allocation or operational placement behaviour changed.
- No formatters, linters, or project-wide test suites were run.
- Commit created for this work; see the final status for its SHA.

## Concerns

- The route-authorisation command from the brief is not fully green because its pre-existing fixtures do not satisfy the Task 2 centre/catalogue schema. The failures are unrelated to duplicate matching.
- The existing Sangat edit page still uses the legacy exact duplicate guard; the new authoritative review flow is wired to Sangat creation and Sevadar registration, which are the duplicate-review entry flows.
- The dialog receives the first candidate from a 409 response. The backend persists the full candidate set returned by the authoritative rerun; a future list-oriented page can expose additional candidates without changing the persistence contract.
## Review remediation changes

- Removed phonetic SQL prefix prefilters. Candidate retrieval is now broad, non-deleted and all-status, with a bounded 10,000-row query cap followed by Python scoring and the requested result limit.
- Returned all scored candidates on duplicate conflicts and redacted cross-centre personal comparison fields for non-national users.
- Enforced strict duplicate request schemas, bounded scores, name-plus-mobile/email high-match gating, and selected-candidate score rechecks.
- Applied `KEEP_EXISTING`, `USE_SUBMITTED` and unchanged decisions to Sangat and Sevadar fields, including emergency-contact decisions. Persisted every candidate ID and score in review rows.
- Fixed multi-candidate dialog selection and prevented live-lookup state churn when the candidate list changes.

## Review remediation verification

```text
cd apps/backend
uv run python -m compileall -q app/api/routes/sangat.py app/api/routes/sevadars.py app/services/sangat_identity.py
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py -q
```

Result: `8 passed`.

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result: unit `8` files / `39` tests passed; component `2` files / `4` tests passed. npm reported its normal `--run` argument-forwarding warnings.

```text
cd apps/backend
uv run python ../../scripts/verify_api_contract.py --write
cd apps/frontend
npm run contract:generate
npm run contract:check
```

Result: all commands passed. Self-review found and fixed a missing query-parameter initialisation, a damaged Sevadar sub-resource block, aggregate-name decision handling, and a candidate-list effect dependency that could churn live lookup state. `git diff --check` passed.

## Scoped re-review round 1 remediation

Fixes applied:

- Initialised selected Sevadar updates and linked `USE_EXISTING` to the selected Sangat.
- Applied `KEEP_EXISTING`, `USE_SUBMITTED` and `LEAVE_UNCHANGED` decisions, including family suburb handling.
- Applied requested waitlist/Pipeline side effects before returning a reused Sangat.
- Redacted cross-centre personal fields in Sangat and Sevadar create conflicts for non-national users. National access retains complete comparison data.
- Replaced the arbitrary 10,000-row matcher cutoff with keyset-paged scoring across every eligible non-deleted Sangat before retaining the bounded top results.
- Added a visible live-match result panel during Sangat entry and included the selected existing-family suburb in requests.
- Reset field and emergency-contact decisions when the selected candidate changes.
- Shared a normalised emergency-contact key across the frontend dialog and Sevadar save path.

Focused backend command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_family_owned_address.py::test_create_sangat_rejects_duplicate_name_and_mobile app/tests/test_family_owned_address.py::test_create_sangat_redacts_cross_centre_duplicate_details app/tests/test_pipeline.py::test_sangat_waitlist_creation_creates_pipeline app/tests/test_pipeline.py::test_reused_sangat_applies_requested_waitlist app/tests/test_sevadar_registration.py::test_duplicate_use_existing_honours_leave_unchanged_suburb app/tests/test_sevadar_registration.py::test_duplicate_registration_redacts_cross_centre_details -q
```

Result: `16 passed`.

Focused frontend command:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result: unit `8` files / `39` tests passed; component `2` files / `5` tests passed. npm reported its normal `--run` argument-forwarding warnings.

Additional verification:

```text
cd apps/backend
uv run python -m py_compile app/services/sangat_identity.py app/api/routes/sangat.py app/api/routes/sevadars.py app/api/routes/duplicate_matching.py
uv run pytest app/tests/test_route_authz.py -q
```

Result: compilation passed. `test_route_authz.py` remains red in unrelated existing fixtures: one centre hierarchy-role validation failure and six `seva_area.parent_centre_id` integrity failures.

Self-review:

- Confirmed complete all-centre, all-status, non-deleted scanning with no arbitrary scan cutoff; only the bounded output list is retained.
- Confirmed create conflicts expose candidate ids, centre and score while cross-centre personal fields are redacted for non-national access.
- Confirmed selected Sevadar decisions no longer raise `NameError`, preserve unchanged suburb, and use one contact-key format.
- Confirmed reused Sangat waitlist fields are applied before the authoritative response.
- Confirmed live requests include Pipeline email and existing-family suburb, and live scores are visible before save.

## Scoped re-review round 2 remediation

Fixes applied:

- Keyed each duplicate-dialog emergency-contact decision by the same normalised name-and-phone key used by `normalise_emergency_contact_key`, including contacts that exist only in the submitted form.
- Passed the reviewed candidate email to Sangat waitlist/Pipeline reuse only for `KEEP_EXISTING` or `LEAVE_UNCHANGED`; `USE_SUBMITTED` continues to pass the submitted email.
- Applied explicit Sevadar email `LEAVE_UNCHANGED` by retaining the selected candidate email, including `None` when the selected Sangat has no existing Sevadar, instead of copying the submitted email.
- Restored the `MAX_SEVADAR_JSON_BYTES` import used by the existing bounded-body and document-upload tests.

Focused backend command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_pipeline.py app/tests/test_sevadar_registration.py -q -o addopts=''
```

Result:

```text
25 passed in 10.42s
```

Focused frontend command:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result:

```text
Unit: 8 test files passed, 39 tests passed
Component: 2 test files passed, 6 tests passed
```

The npm wrapper reported its normal `--run` argument-forwarding warnings.

Self-review:

- Confirmed submitted-only contacts render a decision control and emit the backend-compatible normalised key.
- Confirmed both Sangat email decisions preserve an existing Pipeline email during waitlist reuse.
- Confirmed Sevadar `LEAVE_UNCHANGED` does not copy a submitted email when the selected Sangat has no existing Sevadar.
- Confirmed the request-size constant import is present for both existing bounded-body tests.
- No allocation or placement behaviour changed.
- No formatters, linters or project-wide suites were run.

## Scoped re-review round 4 remediation

Fixes applied:

- Replaced the frontend's normalised string map with an explicit raw-contact decision payload: each decision carries the contact object and one of `KEEP_EXISTING`, `USE_SUBMITTED` or `LEAVE_UNCHANGED`.
- Added backend resolution for the explicit payload. The backend remains the authority for Python `casefold`, underscore preservation, punctuation and whitespace normalisation, so JavaScript and Python cannot diverge.
- Kept candidate and submitted-only contacts in the dialog, including names such as `Alex_B` and `Straße`, without client-side key rewriting.
- Added backend regression coverage for underscore preservation, Unicode casefolding, candidate/submitted-only contacts and decision precedence when casefolded contacts collapse to one backend key.

Focused frontend RED command:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx
```

Result: failed with 2 expected assertions before the explicit payload implementation.

Focused backend RED command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py -q -o addopts=''
```

Result: collection failed with the expected missing `emergency_contact_decision` interface before the backend implementation.

Focused backend GREEN command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_pipeline.py app/tests/test_sevadar_registration.py -q -o addopts=''
```

Result:

```text
28 passed in 8.15s
```

Focused frontend GREEN command:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result: unit `8` files / `39` tests passed; component `2` files / `7` tests passed. npm reported its normal `--run` argument-forwarding warnings.

No formatters, linters or project-wide suites were run.

## Scoped re-review round 5 remediation

Fixes applied:

- Recomputed `normalise_emergency_contact_key(contact)` inside the merged-contact lookup loop before both candidate and submitted lookups. The loop now has no stale key dependency and remains safe when the merged contact list is empty.
- Restored the required scalar `score: number` member in the frontend `DuplicateReviewInput`, matching the dialog payload, backend `DuplicateReviewRequest`, and generated OpenAPI contract.
- Added schema validation to reject non-string emergency-contact decisions with a controlled Pydantic validation error, and kept the service resolver defensive by ignoring malformed decisions instead of performing an unsafe set membership check.

Focused RED tests:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py::test_duplicate_contact_decision_handles_non_string_decisions app/tests/test_sevadar_registration.py::test_malformed_emergency_contact_decision_is_rejected -q
```

Result: both tests failed for the expected defects: the service raised `TypeError` for an unhashable decision and the schema did not raise `ValidationError`.

Focused backend GREEN tests:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_sevadar_registration.py -q
```

Result: `23 passed in 11.09s`.

Required backend route-authorisation command:

```text
cd apps/backend
uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_route_authz.py app/tests/test_sevadar_registration.py -q
```

Result: duplicate matching and registration tests passed. Existing `test_route_authz.py` fixtures remain red because unrelated centre hierarchy-role validation and `seva_area.parent_centre_id` integrity constraints fail before the duplicate route assertions.

Focused frontend tests:

```text
cd apps/frontend
npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx
```

Result: unit `8` files / `39` tests passed; component `2` files / `7` tests passed. npm reported its normal `--run` argument-forwarding warnings.

Amended backend syntax check:

```text
cd apps/backend
uv run python -m py_compile app/services/sangat_identity.py app/api/routes/sevadars.py app/tests/test_sangat_identity_matching.py app/tests/test_sevadar_registration.py
```

Result: passed with no output.

Frontend type and contract checks:

```text
cd apps/frontend
npm run typecheck
npm run contract:check
```

Result: typecheck reports 20 pre-existing diagnostics in three unrelated files (`rotation/board.tsx`, `rotation/feedback-dialog.tsx`, and `seva-dialog.test.tsx`); no diagnostic references the amended duplicate matching files. `npm run contract:check` passed.

Self-review:

- Confirmed every merged-contact iteration computes its own normalised key, including the zero-contact case.
- Confirmed the frontend scalar score remains required and agrees with the backend request and generated OpenAPI schema.
- Confirmed malformed non-string contact decisions fail at the registration schema boundary with 422-compatible validation, while direct service calls cannot raise `TypeError`.
- Confirmed no allocation, placement, matching scope, redaction, or deletion-event behaviour changed.
- No formatters, linters, or project-wide test suites were run.
