# Task 7 implementation report

## Scope

Implemented the eleven UAT/Uday domain fixes from `task-7-brief.md` in the isolated worktree. The changes cover report contracts and exports, Sevadar-owned fields, Sangat field ownership, family-name wording, exact enum values, Clear All filter behaviour, and generated API contract artefacts.

## Behaviour changes

- Certificate and compliance report rows retain the centre identifier in API responses and CSV-backed report data. Focused tests now assert centre IDs.
- Profile certificate PDF output includes certificate review status, including `Expired`. The Sevadar profile route passes certificate status into the PDF input.
- `relevant_experience_yrs` is available on Sevadar detail, register, and update contracts, is persisted during updates and direct registration, appears in the profile view, and is editable in both Sevadar forms.
- Attendance report search is centre-scoped and uses the shared people-search predicate. The same filter is passed to normal report queries, CSV export, export audit scope, query keys, and frontend API parameters. Visible rows use the server-filtered result set rather than applying a second predicate.
- Email, birth year, and current occupation remain absent from Sangat top-level request and detail fields. The nested Sevadar summary carries existing values, and the waitlist pipeline payload is the explicit write path for these Sevadar-owned fields.
- Sangat and Sevadar forms now use the exact API enum values (`MALE`/`FEMALE`, `MR`/`MRS`/`MS`/`OTHER`) and display `Family name` for the approved family-name field.
- Added `Clear All` controls to Sangat, activity log, and certificate, induction, Seva, and attendance report filter toolbars. Controls reset active filter state and pagination-related state; report defaults are restored where required.
- Regenerated `packages/api-contracts/openapi.json` and `openapi-types.ts` after backend contract changes.

## TDD evidence

New regression coverage was written before the corresponding production fixes:

1. `test_profile_pdf_includes_expired_certificate_status` first failed because `ProfileCertItem` did not accept `status`; it now passes.
2. `test_attendance_export_applies_search_filter` first failed because export ignored search and returned both rows; it now passes with one matching row.
3. `test_sevadar_update_accepts_relevant_experience` first failed because the update schema rejected the field; it now passes.
4. `test_sangat_detail_does_not_expose_sevadar_owned_fields` verifies the revised Sangat response boundary.

The focused report fixtures were also updated for the current schema ownership and required `SevaArea.parent_centre_id` values.

## Verification

Backend focused command:

```text
uv run pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_sevadar_profile_export.py app/tests/test_sevadar_attendance_report.py -q
........................                                                 [100%]
```

Result: 24 tests passed.

Frontend focused command:

```text
npm test -- --run src/app/(app)/sangat/new/page.test.tsx src/app/(app)/sangat/[sangatId]/edit/page.test.tsx
```

Result: 8 unit files / 39 tests passed, then 2 component files / 6 tests passed. npm reported its existing argument-parsing warning for the requested command shape.

Contract generation:

```text
uv run python ../../scripts/verify_api_contract.py --write
PASS: API contract artefacts are current
npm run contract:generate
```

`git diff --check` passed after the final edits.

A frontend typecheck was also inspected. It reports unrelated existing diagnostics in rotation components, Seva-area typing, and a Seva-area test; no diagnostics remain in the Task 7 files.

## Delivery notes

No full backend/frontend suite, formatter, linter, or build was run, as required by the task brief. No push was performed.

## Round 1 review fixes

- Restored `centre_id` and `centre_name` on every `SevadarDetail` returned by `get_sevadar`, using the centre values already resolved from the owning Sangat. Added assertions to the registration/profile regression.
- Kept Sevadar-owned Pipeline values inside the nested `SangatSevadarSummary` response and regenerated both API contract artefacts. The Sangat request schema still exposes only the nested `waitlist` payload, with no top-level email, birth year, or occupation fields.
- `sangatToForm` now reads existing Pipeline values from the nested Sevadar response. Existing non-active Pipeline edits therefore retain their values without re-entry; new conversions still require all three fields. The regression verifies an unrelated identity edit submits the retained nested values.

## Review-fix verification

```text
npm run test:component -- 'src/app/(app)/sangat/[sangatId]/edit/page.test.tsx'
RED: 3 passed, 1 failed (existing Pipeline edit submitted no retained fields).
GREEN: 1 file / 4 tests passed.

uv run pytest app/tests/test_pipeline.py -q
Initial run: 2 failed (nested Sevadar response omitted email).
Final run: 7 passed.

uv run pytest app/tests/test_sevadar_registration.py -q
9 passed.

uv run pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_sevadar_profile_export.py app/tests/test_sevadar_attendance_report.py -q
24 passed.

npm run contract:check
PASS

git diff --check
PASS
```

Self-review: centre context is restored at the Sevadar response boundary; profile permissions, edit catalogue state, and related actions can read the centre again. Pipeline ownership remains nested and strict. Existing Pipeline edits retain server values, while a new conversion without a Sevadar still triggers the three required-field checks. No allocation or placement code changed.
