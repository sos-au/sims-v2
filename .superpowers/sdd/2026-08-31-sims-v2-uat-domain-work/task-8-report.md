# Task 8 report — visual and interaction polish

## Changed files

- `apps/frontend/src/app/globals.css`
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx`
- `apps/frontend/src/components/sangat/duplicate-review-dialog.tsx`
- `apps/frontend/src/components/person-delete-dialog.tsx`
- `apps/frontend/src/components/person-delete-dialog.test.tsx`

## Visual and interaction findings fixed

- Duplicate review and permanent deletion dialogs used unstyled, dense native layouts. Added Field Sheet surfaces, bounded scroll regions, responsive comparison/detail rows, semantic labels, clear destructive action treatment and visible focus rings.
- Permanent deletion preflight failure had no usable recovery control. Added `Retry preflight` and a visible error/action treatment. Added explicit Cancel action and pending/retry status treatment.
- Sangat and Sevadar create/edit forms used fixed two-column and repeatable-row grids which overflowed on narrow screens. Added responsive form and repeatable-grid styles, plus Field Sheet treatment to Sevadar forms.
- Pipeline fields now sit in a distinct tinted group and collapse to one column on small screens.
- Catalogue create fields are labelled and catalogue rows/actions wrap on smaller screens. Rename, move, add and descendant-deactivation failures remain visible in the row with a clear corrective next action instead of only a transient toast.
- Form and catalogue mutation failures now remain visible as inline alerts with a `Try again` action or corrective instruction.

## Focused test evidence

Baseline command:

```text
npm test -- --run src/components/person-delete-dialog.test.tsx src/components/sangat/duplicate-review-dialog.test.tsx 'src/app/(app)/settings/seva-areas/page.test.tsx' 'src/app/(app)/sangat/new/page.test.tsx'
```

Result: unit script ran 8 files / 39 tests successfully; component script ran 4 files / 11 tests successfully. npm reported that the extra arguments were passed through to the unit script; this was recorded rather than treated as a focused unit run.

Post-change focused component command:

```text
npx vitest run --config vitest.component.config.ts src/components/person-delete-dialog.test.tsx src/components/sangat/duplicate-review-dialog.test.tsx 'src/app/(app)/settings/seva-areas/page.test.tsx' 'src/app/(app)/sangat/new/page.test.tsx'
```

Result: 4 files passed, 12 tests passed.

Diff integrity command:

```text
git diff --check -- apps/frontend/src/app/globals.css apps/frontend/src/components/person-delete-dialog.tsx apps/frontend/src/components/person-delete-dialog.test.tsx apps/frontend/src/components/sangat/duplicate-review-dialog.tsx apps/frontend/src/app/'(app)'/settings/seva-areas/page.tsx apps/frontend/src/app/'(app)'/sangat/new/page.tsx apps/frontend/src/app/'(app)'/sangat/'[sangatId]'/edit/page.tsx apps/frontend/src/app/'(app)'/sevadars/new/page.tsx apps/frontend/src/app/'(app)'/sevadars/'[sevadarId]'/edit/page.tsx
```

Result: no output; no whitespace errors.

## Browser smoke evidence and blockers

- Frontend launched with `npm run dev` in `apps/frontend`; Next reported `http://localhost:3000` and the port accepted connections.
- Browser navigation to all five route families (`/sangat/new`, Sangat edit, `/sevadars/new`, Sevadar edit, `/settings/seva-areas`) rendered the sign-in redirect without Next compile errors.
- Browser observed the actual sign-in surface at `http://localhost:3000/sign-in?redirect_url=%2Fsangat%2Fnew`: Username and Password textboxes, Show secret and Sign in controls, and visible focus-capable controls were present.
- Authenticated flow blocker: supported `docker compose up` backend startup failed during migration `0114_merge_certificate_and_role_heads -> 0115_domain_contracts` with `sqlite3.IntegrityError: CHECK constraint failed: genderenum`. The login attempt with the documented fixture credentials therefore returned `Invalid username or password.` No authenticated changed surface could be reached.
- Because the backend migration failed before serving the API, the ten fixture-backed smoke flows (waitlist, Pipeline promotion, invalid Active-Seva operation, duplicate resolutions, deletion entry points, National Admin handoff, Satellite catalogue context and descendant blocker) could not be exercised. No claim of completion is made for those blocked flows.

## Self-review

The implementation keeps domain values, ownership, API payloads and allocation behaviour unchanged. It uses the existing Field Sheet tokens and button/dialog primitives, limits shared CSS to Task 8 classes, preserves existing success/error toasts, and adds only visible recovery actions and responsive composition. No formatter, linter or project-wide test suite was run. Remaining risk is runtime-only visual confirmation of authenticated states, blocked by the backend migration failure above.

## Review-fix implementation pass

### Exact changes

- Moved the Field Sheet colour and focus tokens to `:root`, so `DialogPortal` content inherits them outside the `.field-sheet` wrapper.
- Added visible `Existing` and `Submitted` labels to each duplicate comparison value pair on mobile. The desktop comparison keeps its existing compact layout.
- Added a dedicated scan grid track for editable Sevadar certificate rows, with a tablet-sized track set and the existing one-column mobile breakpoint.
- Typed the deletion preflight test state as `PersonDeletionPreflight | undefined`.
- Cleared catalogue create errors after a successful retry and cleared reparent row errors after a successful move.
- Changed operation-less deletion failures to explain that no purge exists and changed the primary action to `Retry deletion`.
- Added focused regression coverage for duplicate labels, operation-less deletion recovery, catalogue create retry and catalogue reparent retry.

### Focused verification

Command:

```text
npx vitest run --config vitest.component.config.ts src/components/sangat/duplicate-review-dialog.test.tsx src/components/person-delete-dialog.test.tsx 'src/app/(app)/settings/seva-areas/page.test.tsx'
```

Result: 3 files passed; 13 tests passed.

Command:

```text
npx tsc --noEmit --incremental false
```

Result: exit 2. No diagnostic points at `person-delete-dialog.test.tsx` or the undefined preflight assignment. Remaining diagnostics include missing `Icon` names in `components/rotation/board.tsx` and `components/rotation/feedback-dialog.tsx`, existing `SevaAreaNode` fixture mismatches in `components/sevadars/seva-dialog.test.tsx` and `app/(app)/settings/seva-areas/page.test.tsx`, and the existing nullable `centreId` error in `app/(app)/settings/seva-areas/page.tsx`.

Command:

```text
git diff --check -- apps/frontend/src/app/globals.css apps/frontend/src/app/'(app)'/settings/seva-areas/page.tsx apps/frontend/src/app/'(app)'/sevadars/'[sevadarId]'/edit/page.tsx apps/frontend/src/components/person-delete-dialog.tsx apps/frontend/src/components/person-delete-dialog.test.tsx apps/frontend/src/components/sangat/duplicate-review-dialog.tsx apps/frontend/src/components/sangat/duplicate-review-dialog.test.tsx
```

Result: no output; no whitespace errors.

### Browser evidence and blockers

- Existing frontend dev process remained ready. Browser navigation to `/sangat/new` at a 390px viewport redirected to `/sign-in?redirect_url=%2Fsangat%2Fnew`.
- Browser observed the rendered sign-in surface with Username and Password textboxes, Show secret and Sign in controls. Authenticated duplicate, deletion and catalogue states were not reachable.
- The backend process remains blocked during migration `0114_merge_certificate_and_role_heads -> 0115_domain_contracts` with `sqlite3.IntegrityError: CHECK constraint failed: genderenum`; fixture login therefore returns `Invalid username or password.` The requested authenticated visual flows remain environment-blocked, with no claim of browser completion.

### Self-review

All seven review findings are addressed in the scoped files. Dialog focus now resolves its outline colour through the document root. The certificate scan track is explicit and remains one column below the existing mobile breakpoint. Mobile duplicate values identify both sides before field resolution. Create, reparent and operation-less deletion errors now clear or recover without stale or impossible purge guidance. Domain ownership, RBAC, enums, payloads and allocation behaviour are unchanged. No formatter, linter or project-wide test suite was run.

## Operations migration review-fix pass

The operations stage now preserves category → area → detail `SevaArea` parentage with stable depth and parent IDs, indexes assignment scope data before area projection, and supports reviewed centre selection for cross-centre area reuse. Assignment decisions preserve source integer IDs when deriving canonical UUIDv5 area IDs, validate reviewed centre selections, and allow reviewed deactivation decisions. Waitlist state and unsupported caller history remain represented by the row-level archive reference because the source contract has no contact-history table.

The runner now checks the operations source disposition invariant across event, area detail, assignment and waitlist rows: every source row must have exactly one `MIGRATE`, `TRANSFORMED`, `ARCHIVED_EXCEPTION` or `QUARANTINED` disposition. Reconciliation digests include all operation target tables. Cross-centre area issues carry exact dependent assignment IDs and hashes without personal values.

Focused verification:

```text
uv run pytest -q tests/test_legacy_migration_operations.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_source.py tests/test_legacy_migration_sevadars.py
```

Result: 5 files passed, 39 tests passed.

```text
uv run python -m py_compile apps/backend/app/legacy_migration/runner.py apps/backend/app/legacy_migration/mappings.py apps/backend/app/legacy_migration/stages/operations.py
```

Result: passed with no output. Formatters, linters and project-wide suites were not run.

Nullable source `transport_id` values now remain valid target `NULL` values instead of creating false waitlist mapping issues.

## Operations migration review rounds 3–4

The review fixes now persist valid event types once, include event-type scope in preflight checks, include event type/category/area in parent identity keys, preserve source code sequence sort order, require assignment areas to be depth-2 leaves, pass the configured family-member bound, reject unsupported deactivation decisions for cross-centre area reuse, and enforce per-table ledger outcomes and target projections. Nullable waitlist transport values remain target `NULL`.

Verification:

```text
uv run pytest -q tests/test_legacy_migration_operations.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_source.py tests/test_legacy_migration_sevadars.py
```

Result: 5 files passed, 39 tests passed.

```text
uv run python -m py_compile app/legacy_migration/runner.py app/legacy_migration/mappings.py app/legacy_migration/stages/operations.py
```

Result: passed with no output.

## Operations migration review round 5

Area timestamp conversion now creates a row-level migration issue and quarantine disposition instead of failing the whole stage. Reused-area preflight carries every dependent assignment ID and hash. Area archive decisions require exact dependent evidence before dependent assignments receive archived dispositions. Parent area IDs include category and event type, and unresolved reused areas never select an arbitrary centre.

Verification:

```text
uv run pytest -q tests/test_legacy_migration_operations.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_source.py tests/test_legacy_migration_sevadars.py
```

Result: 5 files passed, 39 tests passed.

```text
uv run python -m py_compile apps/backend/app/legacy_migration/runner.py apps/backend/app/legacy_migration/mappings.py apps/backend/app/legacy_migration/stages/operations.py
```

Result: passed with no output.

## Operations migration review round 6

Detail areas now have explicit required codes and depth 2. Timestamp failures use the current row source reference. Duplicate waitlist identities receive row-level quarantine dispositions before flush. Caller comments and attempt counts map to notes, and revised waitlist actors map to migrated users with unresolved references quarantined.

Verification:

```text
uv run pytest -q tests/test_legacy_migration_operations.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_source.py tests/test_legacy_migration_sevadars.py
```

Result: 5 files passed, 39 tests passed.

The final correction restores required `original_waitlisted_at` and assignment `end_date` projections. Source revised waitlist actors are sevadar references, so they are retained in notes and protected archive evidence rather than incorrectly linked to users.

Final focused verification: 5 files passed, 39 tests passed; all three migration modules compiled successfully.

Final blocker corrections restored valid area loop execution, detail event type linkage, operation model imports, event audit actors, assignment end dates/comments, fixed 7,696 assignment-count enforcement, reviewed-area requirements for deactivation, and category/Seva Area code-family validation.

Final verification: 5 focused migration test files passed (39 tests); runner, mapping and operations modules compiled successfully.

## Operations migration review round 8

Event types now transform legacy codes to canonical target codes while retaining source-key identities. Events and assignments enforce date ordering before import. Hierarchy failures are contained at row level, with complete ledger outcomes. Reused-area archives require explicit dependent evidence and decisions. Detail, parent and category area activity now preserves source/code-family status. Assignment comments and event audit actors remain in target projections.

Verification: focused migration tests passed (39 tests); runner, mappings and operations modules compiled successfully.

Hierarchy cycle and missing-parent failures now produce one stable quarantine issue and ledger disposition per affected source area row rather than escaping as a stage failure.

Review round 9 adds strict assignment and waitlist date ordering, recognises inactive status from status-code descriptions, and preserves generated category activity from source code effective status.

Review round 10 carries each area row's own category and parent code records into projection and quarantines canonical event-type code collisions before flush with dependency evidence.

Review round 11 also preserves source assignment status and canonicalises unknown event codes with separator-insensitive normalisation. Waitlist rows with a source Sevadar revised actor now quarantine because the target has no valid User relationship.

## Operations migration review round 12

Operation dependency evidence now uses typed source keys (`table:primary_key`) so reused integer IDs cannot be confused across event, area and Sevadar tables. Unknown event type codes collapse repeated separator runs before canonical comparison. Event type rows are ledgered by the operations stage: valid rows migrate, canonical collisions quarantine, and invalid mappings quarantine; the reference stage still imports their configuration rows without creating duplicate ledger entries.

Verification: `uv run python -m py_compile app/legacy_migration/stages/reference.py app/legacy_migration/stages/operations.py` passed; the five focused migration test files passed (39 tests).

## Operations migration review round 13

Archived area decisions now populate the assignment archive map, so dependent assignments receive matching `ARCHIVED_EXCEPTION` outcomes. Areas without inferred centre scope require a reviewed `MIGRATE` decision with an existing source and target centre, or an explicit `ARCHIVE` decision; otherwise they quarantine. Event aliases are resolved after canonical normalisation, empty canonical codes quarantine, and reference-stage event-type errors do not create duplicate ledger entries.

Verification: operation and reference modules compiled; five focused migration test files passed (39 tests); a disposable fixture migration smoke reached `BLOCKED` without a stage failure or ledger inventory mismatch.

## Operations migration review round 14

Unresolved area decisions now pass the reviewed centre-selection rules in the mapping validator. Event Type mapping errors propagate as operations-owned quarantine outcomes without duplicate ledger records. Area and event target validation errors quarantine individual rows. Synthetic hierarchy identifiers encode composite source components, and source sequence zero is preserved. The fixed 7,696 assignment invariant now reports a blocked reconciliation result rather than a failed technical run.

Verification: four migration modules compiled; five focused migration test files passed (39 tests); the disposable fixture migration smoke reached `BLOCKED` with no stage failure or ledger inventory mismatch.

## Operations migration review round 15

The unresolved-area decision kind is now accepted by reviewed decision validation. Event Type mapping errors propagate to the operations-owned ledger outcome. Assignment start dates remain optional while end-before-start validation applies only when both dates exist. Area and event target construction remains within row-level data-error handling, composite hierarchy keys are length-encoded, source sequence zero is preserved, and reconciliation reports a stable assignment invariant with observed and expected counts before blocking.

Verification: mappings, runner, reference and operations modules compiled; five focused migration test files passed (39 tests); clean disposable migration smoke reached `BLOCKED` without stage failure or ledger inventory mismatch.

## Operations migration review round 16

Final runner verification restores Sevadar ownership/count checks before digest and provenance sealing. The 7,696 assignment invariant is diagnosed independently of earlier blocked stages, with a stable issue identifier and observed/expected counts in the final report; blocked runs never seal.

Verification: mappings, runner, reference and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke remained `BLOCKED` without stage failure or ledger inventory mismatch.

## Operations migration review round 17

Media review gates now rewrite the final report with an explicit gate and review count. Before sealing, reconciliation computes a deterministic full-row assignment projection digest from source row hashes, ledger dispositions (including archive outcomes), target IDs and target assignment fields; missing ledger or target projections fail closed. The digest is included in the sealed report.

Verification: mappings, runner, reference and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke remained `BLOCKED` without stage failure or ledger inventory mismatch.

## Operations migration review round 18

Area-reuse evidence now uses full source assignment rows, matching preflight hashes. Archived areas carry their dependent evidence and assignments reject contradictory migrate/deactivate decisions instead of applying an implicit archive cascade. Composite area IDs are collision-safe, and removed waitlist entries preserve their updated timestamp in `removed_at`.

Verification: mappings, runner, reference and operations modules compiled; five focused migration test files passed (39 tests); disposable migration smoke reached `BLOCKED` with an explicit operations-reconciliation stage and no technical stage failure.

## Operations migration review round 19

Assignment reconciliation now derives expected target IDs, relationships, role/status mappings, dates and comments from full source rows and compares them with target rows for every migrated assignment; archived and other non-target dispositions remain in the digest with their exact ledger outcomes. Area archive decisions require matching dependent evidence and reject contradictory per-assignment decisions. Malformed centre scope values are skipped for later row-level quarantine, removed waitlist timestamps remain preserved, and the archived-map annotation matches its payload.

Verification: runner and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke reached `BLOCKED` with explicit reconciliation detail and no technical stage failure.

## Operations migration review round 20

Assignment projection reconciliation now compares source-derived expected IDs, relationships, role/status mappings, dates and comments with observed target fields, including reviewed assignment decisions. Area archives require matching dependent evidence and cannot override contradictory assignment decisions. Removed waitlist rows preserve lifecycle timestamps.

Verification: runner and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke reached `BLOCKED` with explicit reconciliation detail and no technical stage failure.

## Operations migration review round 21

Assignment contradiction issues retain exact event, area and Sevadar evidence. Malformed centre rows retain their full source references while excluding invalid centres from scope sets. Assignment digest dates use the same ISO normalisation as projections, and area archive entries require exact dependent evidence plus a reviewed assignment decision; no wildcard cascade remains. Area-reuse preflight now creates per-assignment scope issues so decisions resolve by issue ID.

Verification: runner and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke reached `BLOCKED` with explicit reconciliation detail and no technical stage failure.

## Operations migration review round 22

Malformed centre values now use a shared invalid-scope sentinel in runtime and preflight evidence. Assignment projection decisions resolve from generated scope issue IDs, importer-compatible date normalisation is used, and target digest comparison includes created and updated audit actors.

Verification: runner and operations modules compiled; five focused migration test files passed (39 tests); clean migration smoke remained `BLOCKED` with explicit reconciliation detail and no technical stage failure.

## Operations migration review round 23

Assignment projection reconciliation now initialises the reviewed area selection before applying it, and DEACTIVATE decisions use the inactive target status without requiring a source status mapping. Mixed valid and malformed centre scopes use deterministic ordering with sentinel-aware type annotations. Waitlist rows with a source Sevadar revision actor remain explicitly quarantined because no target User relationship exists; the mapping issue and ledger disposition preserve this blocking evidence.

Verification: runner and operations modules compiled; five focused migration test files passed (39 tests).

## Operations migration review round 24

Assignment reconciliation now streams table-filtered ledger records and resolves event, area and Sevadar evidence per assignment instead of materialising complete source tables. Final reconciliation evidence records the assignment disposition breakdown for MIGRATE, TRANSFORMED, ARCHIVED_EXCEPTION and QUARANTINED outcomes, with the breakdown total checked against the 7,696 assignment contract.

Verification: runner and ledger modules compiled; five focused migration test files passed (40 tests); clean migration smoke exposed the expected assignment count gate and persisted the disposition breakdown and total in final-report.json.

## Operations migration review round 25

Assignment projection reconciliation now obtains one ledger record per source assignment and updates the digest incrementally. It no longer retains the assignment ledger map or complete projection list, so comments and other source text remain bounded to the current row.

Verification: runner and ledger modules compiled; five focused migration test files passed (40 tests).

## Operations migration review round 26

Operations now uses the reviewed `Seva Category` source domain, the six real `Waitlist Status` values, all fixture assignment roles and statuses, and TRAIN-to-PUBLIC transport mapping. Area statuses CLOSD, INACTV and P2014 project inactive even when descriptions are not relied on. Mapping contracts and focused tests cover the catalogue values and inactive-area semantics.

Verification: runner, mappings and operations modules compiled; five focused migration test files passed (42 tests); clean migration smoke reached expected BLOCKED gates without technical stage errors.
