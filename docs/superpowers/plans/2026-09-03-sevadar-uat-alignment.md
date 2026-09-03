# Sevadar UAT alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring Sevadar creation, editing, identifiers, reports and profile export to the approved v1-aligned UAT contract. Remove `year_initiated` from the v2 application, preserve the v1 numeric Sevadar ID under the canonical `simsv1_sevadar_id` name, persist the v1 state-prefixed card ID, and make parent/guardian fields explicit for under-14 applications.

**Architecture:** Keep the existing FastAPI/SQLModel/Alembic and React/Next.js structure. Add one small identifier formatter for import and fixture boundaries, store the historical v1 card ID as immutable Sevadar data, and expose it beside the renamed numeric ID in existing response/report shapes. Keep emergency contacts normalised in the existing `EmergencyContact` table; make the create/edit pages provide two labelled parent/guardian rows and a separate Other emergency contacts section. Keep the existing field-sheet design system and shared primitives. Extend the profile PDF DTO with certificate expiry data rather than adding a second certificate query.

**Tech Stack:** Python 3.14, FastAPI, SQLModel, Alembic, SQLite, pytest, React/Next.js, TypeScript, Vitest, ESLint, Prettier, browser smoke testing.

**Spec:** `docs/superpowers/specs/2026-09-03-sevadar-uat-alignment-design.md`

## Global constraints

- Preserve the v1 physical-form field order and labels where the new Sevadar form represents the same workflow: personal/contact details, Sevadar details, parents for under-14 applicants, work experience, induction and comments.
- Do not add v1 fields that are absent from the visible legacy admin fieldset. In particular, do not add a `previous_occupation` form field or duplicate `parent_1_*`/`parent_2_*` API columns.
- Parent/guardian data remains in `EmergencyContact`; do not create duplicate parent columns or a second contact table.
- The first parent/guardian row is required only when the Sevadar is under 14 and status is Active. The second row is optional. The backend remains authoritative for this rule.
- Existing parent/guardian contacts that exceed the two dedicated rows must survive an edit through the Other emergency contacts collection.
- `simsv1_sevadar_id` and `simsv1_card_id` are read-only historical values. New v2 Sevadar registrations do not accept either field.
- `simsv1_card_id` is calculated once from the v1 numeric ID and the centre state. It is not recalculated when a current v2 Sevadar changes centre.
- The v1 state prefix map is exact: NSW `2`, VIC `3`, QLD `4`, SA `5`, WA `6`, TAS `7`, ACT `25`, NT `0`; all other values use `99`.
- Remove `year_initiated` from live models, request/response contracts, routes, fixtures, imports, hosted-guest packets, reports and frontend code. Historical migrations and source-boundary names may retain it only where required to describe old data.
- Keep the v2 `id_card.card_code` and its existing `Card ID` report column. `SIMSv1_Card_ID` is a separate historical value.
- CSV headers for the retained old numeric value use exact `SIMSv1_Sevadar_ID`; reports that include a Sevadar ID also include `SIMSv1_Card_ID`.
- Keep SQL parameterisation, API boundary schemas, test database isolation and existing audit/storage abstractions.
- Use British/Australian English in new copy and comments. Do not add decorative UI, remote fonts, or a new design-token subsystem.
- Write a failing focused test before each behavioural implementation step. Run only the focused test while iterating; run repository gates in the final verification task.
- Do not run formatters, linters, or project-wide test suites in an implementation subtask. Run them once in final verification.

## File map

### Backend model, migration and identifier contract

- Modify `apps/backend/app/models/sevadar.py`: replace `legacy_sevadar_id` with `simsv1_sevadar_id`, add nullable indexed `simsv1_card_id`, remove `year_initiated` from the table and all live request/read schemas.
- Modify `apps/backend/app/services/identifiers.py`: add the exact v1 state-prefix formatter and rename field-specific legacy-ID arguments to `simsv1_sevadar_id`.
- Modify `apps/backend/app/services/people_search.py`: allow multiple numeric identifier columns and preserve name/phone matching.
- Create `apps/backend/app/alembic/versions/0124_rename_sevadar_identifiers.py`: rename the persisted numeric column, add/index the card column and backfill existing rows from centre state.
- Create `apps/backend/app/alembic/versions/0125_drop_sevadar_year_initiated.py`: drop the live column with a reversible downgrade.
- Modify `apps/backend/app/fixtures.py`, `apps/backend/fixtures/demo/operational.json` and `apps/backend/fixtures/demo/synthetic_profiles.json`: use `simsv1_sevadar_id`, remove `year_initiated`, accept an optional card ID and derive it when omitted.
- Rename `apps/backend/scripts/backfill_legacy_sevadar_id.py` to `apps/backend/scripts/backfill_simsv1_sevadar_id.py`: populate the renamed numeric ID and the historical card ID from existing aliases and centre state.
- Modify `apps/backend/scripts/migrate_legacy.py` and `apps/backend/scripts/migrate_certificates.py`: retain source-boundary v1 names only where they describe imported source data, map target writes to the new names, remove year import and derive the v1 card ID.
- Modify `apps/backend/app/models/hosted_guest.py`, `apps/backend/app/services/guest_handoff.py` and `apps/frontend/src/lib/hosted-guests-api.ts`: remove `year_initiated` from the handoff payload and import/export flow.

### Backend routes, operational services and reports

- Modify `apps/backend/app/api/routes/sevadars.py`: expose both historical IDs in list/detail DTOs, update all SQL and mutations to the new numeric field, remove year handling, preserve contact replacement behaviour, and include certificate expiry in profile PDF input.
- Modify `apps/backend/app/models/check_in.py` and `apps/backend/app/api/routes/qr_credentials.py`: rename the old numeric response field and expose the historical card ID in QR preview data.
- Modify `apps/backend/app/models/id_card.py` and `apps/backend/app/api/routes/id_cards.py`: rename the old numeric field and expose the historical card ID in card and paper-print responses.
- Modify `apps/backend/app/api/routes/rotation.py`, `apps/backend/app/services/audit_explorer.py`, `apps/backend/app/services/id_cards.py`, `apps/backend/app/services/presentation_filenames.py`, `apps/backend/app/services/sevadar_attendance_report.py` and every other live caller found by the identifier sweep: use the canonical names without compatibility aliases.
- Modify `apps/backend/app/services/attendance_register_export.py`, `certificate_report.py`, `compliance_report.py`, `id_card_list_export.py`, `induction_report.py`, `seva_assignment_list_export.py` and `sevadar_list_export.py`: rename report fields and headers, select/map `simsv1_card_id`, and write `SIMSv1_Sevadar_ID`/`SIMSv1_Card_ID` values without changing the current v2 card-code column.
- Modify `apps/backend/app/services/sevadar_profile_pdf.py`: carry `expiry_date` in `ProfileCertItem` and render it beside the certificate status so expired certificates show `Expired` and the stored expiry date.
- Modify relevant backend tests under `apps/backend/app/tests`: update canonical names and headers, add migration/fixture/card-ID/search coverage, and add a route-level profile PDF test with a persisted expired certificate.

### Frontend

- Regenerate `packages/api-contracts/openapi.json` and `packages/api-contracts/openapi-types.ts` from the backend contract; update `apps/frontend/src/lib/api-types.ts` consumers through the generated types rather than hand-editing generated output.
- Modify `apps/frontend/src/app/(app)/sevadars/new/page.tsx` and `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`: remove year initiated, preserve the v1-aligned field sequence, use explicit parent rows and Other emergency contacts, auto-show parent rows for under-14 applicants or saved parent contacts, validate inline, preserve extra contacts, and submit only the normalised `emergency_contacts` payload.
- Create `apps/frontend/src/components/sevadars/parent-contact-fields.tsx` or the smallest shared component justified by the current form conventions: render two labelled parent/guardian rows, relationship/name/phone inputs, required state and concise helper text using existing field-sheet primitives.
- Create `apps/frontend/src/lib/sevadar-contact-fields.ts` or the smallest shared pure helper: split existing contacts into two parent slots plus extras, merge them back without data loss, and identify complete/partial rows for validation.
- Modify `apps/frontend/src/app/(app)/sevadars/page.tsx`, `sevadars/[sevadarId]/page.tsx`, `id-cards/page.tsx`, `id-cards/print/page.tsx`, `components/attendance/qr-check-in.tsx` and other live consumers: use the renamed numeric ID and show the historical card ID where the response provides it.
- Modify `apps/frontend/src/app/(app)/sevadars/new/page.test.tsx` and `sevadars/[sevadarId]/edit/page.test.tsx` (create them if absent): cover the under-14 conditional, two parent rows, partial-row errors, Other emergency contact separation and edit preservation.

## Implementation tasks

### Task 1: Lock the canonical identifier and year-removal contracts

**Files:**
- Test: `apps/backend/app/tests/test_schema_integrity.py`, `apps/backend/app/tests/test_sevadar_registration.py`, `apps/backend/app/tests/test_people_search.py` (create if the existing search tests do not cover the helper)
- Modify: `apps/backend/app/models/sevadar.py`, `apps/backend/app/services/identifiers.py`, `apps/backend/app/services/people_search.py`

**Interfaces:**
- `Sevadar.simsv1_sevadar_id: int | None` remains the imported numeric v1 identifier.
- `Sevadar.simsv1_card_id: str | None` is the persisted state-prefixed v1 card ID.
- `format_simsv1_card_id(state: str | None, simsv1_sevadar_id: int | None) -> str | None` returns `None` for incomplete inputs and otherwise returns the mapped prefix plus the decimal numeric ID.
- `apply_search(..., numeric_id_cols: list[str] | None = None)` matches the search value against every supplied numeric/string identifier column.
- `SevadarRegister`, `SevadarUpdate`, `SevdarCreate` and `SevdarRead` contain no `year_initiated` field; read schemas expose the two historical IDs and create/update schemas expose neither.

- [ ] **Step 1: Write failing contract tests.**

```python
def test_simsv1_card_id_uses_the_v1_state_prefix_map():
    assert format_simsv1_card_id("VIC", 42) == "342"
    assert format_simsv1_card_id("ACT", 42) == "2542"
    assert format_simsv1_card_id("unknown", 42) == "9942"
    assert format_simsv1_card_id(None, 42) is None


def test_live_sevadar_contract_has_no_year_initiated():
    assert "year_initiated" not in Sevadar.model_fields
    assert "year_initiated" not in SevadarRegister.model_fields
    assert "year_initiated" not in SevadarUpdate.model_fields
    assert "simsv1_sevadar_id" in Sevadar.model_fields
    assert "simsv1_card_id" in Sevadar.model_fields
```

Add a search test that creates one Sevadar with `simsv1_sevadar_id=42` and `simsv1_card_id="342"`, then proves `search=42` and `search=342` each return that record.

- [ ] **Step 2: Run the focused tests and confirm they fail for the old contract.**

Run from `apps/backend`:

```bash
uv run pytest app/tests/test_schema_integrity.py app/tests/test_sevadar_registration.py app/tests/test_people_search.py -q
```

The red result must identify the old field and missing formatter/search-list support, not a test collection or environment error.

- [ ] **Step 3: Implement the canonical model and helper contract.**

Replace field-specific runtime references to `legacy_sevadar_id` with `simsv1_sevadar_id`, add `simsv1_card_id`, remove `year_initiated`, and add the bounded formatter with the exact map above. Update `people_search` to build one parameterised numeric predicate per requested column and update its two callers to pass both historical Sevadar ID columns. Do not add a compatibility parameter or property for the old field.

- [ ] **Step 4: Run the focused tests and confirm they pass.**

```bash
uv run pytest app/tests/test_schema_integrity.py app/tests/test_sevadar_registration.py app/tests/test_people_search.py -q
```

### Task 2: Migrate persisted data and repair imports/fixtures

**Files:**
- Test: `apps/backend/app/tests/test_schema_integrity.py`, `apps/backend/app/tests/test_fixtures.py`, `apps/backend/app/tests/test_certificate_migration.py`, create `apps/backend/app/tests/test_simsv1_identifiers.py`
- Create: `apps/backend/app/alembic/versions/0124_rename_sevadar_identifiers.py`, `apps/backend/app/alembic/versions/0125_drop_sevadar_year_initiated.py`, `apps/backend/scripts/backfill_simsv1_sevadar_id.py`
- Rename/delete: `apps/backend/scripts/backfill_legacy_sevadar_id.py`
- Modify: `apps/backend/app/fixtures.py`, `apps/backend/scripts/migrate_legacy.py`, `apps/backend/scripts/migrate_certificates.py`, both demo fixture JSON files

**Interfaces and data rules:**
- Migration `0124` follows `0123_restore_rotation_cycle_uniqueness` and renames the column in place, preserving values; it adds nullable indexed `simsv1_card_id` and fills it from the current centre state plus the imported numeric ID. Rows without either input remain null.
- Migration `0125` follows `0124` and drops `sevadar.year_initiated`; downgrade restores a nullable column only.
- The import script maps source `sevamgmt_sevadar.id` to `simsv1_sevadar_id`, computes the card ID from the source person’s centre state, and does not select/write `year_initiated`.
- Fixture payloads allow `simsv1_sevadar_id` and optional `simsv1_card_id`; missing card IDs are derived from the fixture Sangat centre state. `year_initiated` is rejected as an unknown live fixture field.
- The renamed backfill script reads the existing legacy alias value, writes the canonical numeric field and derives the card ID from the linked current centre. It does not overwrite a non-null card ID.

- [ ] **Step 1: Write failing migration, fixture and import tests.**

Cover:

```python
def test_fixture_seed_derives_simsv1_card_id_for_vic_centre(...):
    # Seed a fixture Sevadar with simsv1_sevadar_id=9001 and no explicit card ID.
    # Assert the stored values are 9001 and 39001.


def test_fixture_seed_rejects_year_initiated(...):
    with pytest.raises(ValueError, match="year_initiated"):
        validate_synthetic_profile_payload({"year_initiated": 2020})


def test_identifier_migrations_rename_and_drop_without_losing_values(...):
    # Upgrade a disposable database through 0125.
    # Assert existing numeric IDs survive, VIC/NSW/unknown cards are 3/2/99 prefixed,
    # and year_initiated is absent from the live table.
```

Add an import test using a v1 row and assert the target Sevadar receives the canonical numeric ID and computed card ID. Keep source-only fixture keys clearly scoped to the legacy input boundary.

- [ ] **Step 2: Run the focused tests and confirm they fail before migration/import changes.**

```bash
uv run pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_certificate_migration.py app/tests/test_simsv1_identifiers.py -q
```

- [ ] **Step 3: Implement migrations and data-boundary changes.**

Use the repository’s SQLite batch-alter patterns. Keep the old historical migration files immutable. Update fixture validation/seeding and both demo payload files. Rename the backfill script and update any live documentation or command references; leave historical migration prose untouched. Ensure imports do not recompute a persisted card ID during ordinary v2 edits.

- [ ] **Step 4: Run the focused migration and import tests.**

```bash
uv run pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_certificate_migration.py app/tests/test_simsv1_identifiers.py -q
```

### Task 3: Cut over routes, hosted guest flow and report contracts

**Files:**
- Test: all backend tests with old live identifier/header references, especially `test_attendance_register_export.py`, `test_audit_explorer.py`, `test_document_presentation_filenames.py`, `test_id_card_list_export.py`, `test_id_card_paper_print.py`, `test_id_cards_register.py`, `test_route_authz.py`, `test_seva_assignment_list_export.py`, `test_sevadar_list_export.py`, `test_sevadar_search_alt_phone.py`, `test_compliance_report.py`, `test_certificate_report.py` and `test_induction_report.py`
- Modify: `apps/backend/app/api/routes/sevadars.py`, `qr_credentials.py`, `id_cards.py`, `rotation.py`, `apps/backend/app/api/routes/reports_*.py`
- Modify: `apps/backend/app/models/check_in.py`, `id_card.py`, `hosted_guest.py`
- Modify: `apps/backend/app/services/guest_handoff.py`, `audit_explorer.py`, `attendance_register_export.py`, `certificate_report.py`, `compliance_report.py`, `id_card_list_export.py`, `id_cards.py`, `induction_report.py`, `presentation_filenames.py`, `seva_assignment_list_export.py`, `sevadar_attendance_report.py`, `sevadar_list_export.py`

**Interfaces:**
- Every live API response that currently exposes the old numeric field uses `simsv1_sevadar_id`; relevant Sevadar/card/QR DTOs additionally expose `simsv1_card_id`.
- Sevadar list search matches both historical numeric ID and historical card ID.
- Report row models use canonical field names. CSVs use `SIMSv1_Sevadar_ID` and `SIMSv1_Card_ID` while retaining `Card ID`, `Card Code` and `Sevadar ID` meanings for current v2 identifiers.
- Hosted guest packet no longer contains `year_initiated`, and export/import hashes remain symmetric after the field removal.

- [ ] **Step 1: Update tests to the new contract first.**

Change test fixtures and assertions to use `simsv1_sevadar_id`/`simsv1_card_id`, update exact CSV header arrays, and add assertions that the new columns contain the expected values. Add negative assertions that the old JSON response keys and `year_initiated` are absent. Add a hosted-guest round-trip test proving payload hash/export/import still works without the removed field.

- [ ] **Step 2: Run focused route/report tests and record the red failures.**

```bash
uv run pytest app/tests/test_attendance_register_export.py app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_id_card_list_export.py app/tests/test_induction_report.py app/tests/test_seva_assignment_list_export.py app/tests/test_sevadar_list_export.py app/tests/test_sevadar_search_alt_phone.py app/tests/test_route_authz.py -q
```

- [ ] **Step 3: Implement the live cutover.**

Update SQL selections, DTO construction and presentation helpers throughout the listed route/service files. Add the historical card selection wherever an old numeric Sevadar ID is returned in a Sevadar/card/QR response or report row. Keep current v2 card code generation separate. Remove hosted guest year selection, packet field and import assignment. Run a repository-wide live-code sweep for `legacy_sevadar_id` and `year_initiated`; only historical migrations and explicit source-boundary import keys may remain.

- [ ] **Step 4: Run the focused route/report tests and confirm green.**

```bash
uv run pytest app/tests/test_attendance_register_export.py app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_id_card_list_export.py app/tests/test_induction_report.py app/tests/test_seva_assignment_list_export.py app/tests/test_sevadar_list_export.py app/tests/test_sevadar_search_alt_phone.py app/tests/test_route_authz.py -q
```

### Task 4: Implement SV11 expired certificate output

**Files:**
- Test: `apps/backend/app/tests/test_sevadar_profile_export.py`
- Modify: `apps/backend/app/services/sevadar_profile_pdf.py`, `apps/backend/app/api/routes/sevadars.py`

**Interfaces:**
- `ProfileCertItem` carries `expiry_date: str | None`.
- `_detail_to_profile_pdf_input` maps the persisted certificate expiry date without filtering expired rows.
- The PDF certificate line contains the certificate name, title-cased status (including `Expired`) and the ISO expiry date when present.

- [ ] **Step 1: Write failing renderer and real-route tests.**

Extend the direct renderer test with `ProfileCertItem(name="WWCC", status="Expired", expiry_date="2025-06-30")` and assert the generated PDF content contains both `Expired` and `2025-06-30`. Add a route-level test that creates a certificate type and persisted expired certificate, calls `GET /api/v1/sevadars/{id}/profile/export`, decompresses PDF content with the existing helper and asserts the status/date are present. Use a sighted review status so expiry status is the visible status under the existing review precedence rule.

- [ ] **Step 2: Run the focused profile tests and confirm the mapping test fails.**

```bash
uv run pytest app/tests/test_sevadar_profile_export.py -q
```

- [ ] **Step 3: Carry expiry through the existing profile mapping and renderer.**

Add the optional field to the DTO, map `c.expiry_date` from the existing detail certificate list, and format the certificate value with stable plain text such as `WWCC (Expired; expires 2025-06-30)`. Do not add a second certificate query or drop expired rows.

- [ ] **Step 4: Run the focused profile tests and confirm green.**

```bash
uv run pytest app/tests/test_sevadar_profile_export.py -q
```

### Task 5: Align Sevadar create/edit forms with the physical application workflow

**Files:**
- Test: create/modify `apps/frontend/src/app/(app)/sevadars/new/page.test.tsx` and `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.test.tsx`
- Create: `apps/frontend/src/components/sevadars/parent-contact-fields.tsx`, `apps/frontend/src/lib/sevadar-contact-fields.ts` unless an existing shared form location is proven more appropriate during implementation
- Modify: `apps/frontend/src/app/(app)/sevadars/new/page.tsx`, `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`

**Interfaces and interaction rules:**
- Contact form state keeps the existing API row shape (`name`, `phone`, `relationship`, `is_primary`, `notes`) and does not add parent-specific API fields.
- `splitParentContacts(contacts)` assigns the first two parent/guardian contacts to the dedicated slots and leaves all remaining contacts, including extra parent/guardian rows, in `otherContacts`.
- `mergeContactSections(parentContacts, otherContacts)` emits trimmed normalised API rows and preserves notes/primary flags for every retained row.
- The parent section is visible when `age < 14` or saved parent/guardian contacts exist. It is not controlled by a manual toggle.
- The first parent row is visibly required only for an under-14 Active Sevadar. A partial row has an inline correction message and blocks submit; a complete row needs name and phone. The second row is optional but a partial second row is also rejected rather than silently discarded.
- Generic rows are labelled “Other emergency contacts”; new rows offer only non-parent relationships, while existing parent/guardian extras remain editable and preserved.
- Use `Field`, `inputStyle`, existing `.field-sheet` classes and the current form spacing. Do not introduce a new visual subsystem. Give inputs explicit labels, `autocomplete` values where valid, and visible focus/error states.

- [ ] **Step 1: Write failing component/helper tests.**

Test the pure helper first:

```typescript
it("keeps more than two parent contacts when splitting and merging", () => {
  const contacts = [
    parent("Mum", "0400000001"),
    parent("Dad", "0400000002"),
    parent("Aunt", "0400000003"),
    other("Neighbour", "0400000004"),
  ];
  const sections = splitParentContacts(contacts);
  expect(mergeContactSections(sections.parentContacts, sections.otherContacts)).toEqual(contacts);
});
```

Add page tests that render create/edit with mocked hooks and prove:

1. an adult starts without the parent section;
2. changing birth year to under 14 displays two labelled rows and the required instruction;
3. an under-14 Active submit with no first parent row shows an inline error and does not call registration;
4. a complete first row serialises as `relationship: "PARENT"` and the second complete row as `"GUARDIAN"`;
5. an edit with three saved parent contacts shows two dedicated rows plus one preserved Other row and submits all three.

- [ ] **Step 2: Run focused component tests and confirm red.**

Run from `apps/frontend` with Node 24/npm 12:

```bash
npm run test:component -- src/app/\(app\)/sevadars/new/page.test.tsx src/app/\(app\)/sevadars/\[sevadarId\]/edit/page.test.tsx
```

- [ ] **Step 3: Extract the shared contact split/merge helper and parent field component.**

Keep the component controlled by each page’s existing state and mutation flow. Move only duplicated parent/contact mechanics to shared code; leave page-specific duplicate-review and photo/resource behaviour in place. Place the parent section immediately after personal details to match the legacy Parents Contact Information fieldset. Rename the old generic heading and helper copy to describe Other emergency contacts in plain language. Remove `year_initiated` from initial state, submission payloads and field markup.

- [ ] **Step 4: Run focused component tests and confirm green.**

```bash
npm run test:component -- src/app/\(app\)/sevadars/new/page.test.tsx src/app/\(app\)/sevadars/\[sevadarId\]/edit/page.test.tsx
```

### Task 6: Regenerate contracts and update all frontend consumers

**Files:**
- Modify/generated: `packages/api-contracts/openapi.json`, `packages/api-contracts/openapi-types.ts`, `apps/frontend/src/lib/api-types.ts` consumers
- Modify: `apps/frontend/src/app/(app)/sevadars/page.tsx`, `sevadars/[sevadarId]/page.tsx`, `id-cards/page.tsx`, `id-cards/print/page.tsx`, `components/attendance/qr-check-in.tsx`, `apps/frontend/src/lib/hosted-guests-api.ts`

- [ ] **Step 1: Write failing type/contract assertions.**

Update the affected UI tests and add compile-time usage of `simsv1_sevadar_id`/`simsv1_card_id`; assert no frontend form payload contains `year_initiated` and no live consumer reads the removed identifier key.

- [ ] **Step 2: Run contract/type checks and capture red output.**

```bash
npm run contract:check
npm run typecheck
```

- [ ] **Step 3: Regenerate and cut over consumers.**

Run `npm run contract:generate` after the backend OpenAPI is complete. Update labels and display references so operators can distinguish current `Card ID` from historical `SIMSv1 Card ID` and historical `SIMSv1 Sevadar ID`. Remove the year from hosted-guest types and all UI display logic. Keep the existing `displayReference` fallback behaviour with the renamed numeric field.

- [ ] **Step 4: Run contract and focused frontend checks.**

```bash
npm run contract:check
npm run typecheck
npm run test:component -- src/app/\(app\)/sevadars/new/page.test.tsx src/app/\(app\)/sevadars/\[sevadarId\]/edit/page.test.tsx
```

## Final verification and review

- [ ] **Step 1: Run the disposable database migration verification and API contract verification.**

From `apps/backend`:

```bash
uv run python scripts/verify_test_db.py
uv run python scripts/verify_api_contract.py
```

Confirm the migration chain has one head, `0125_drop_sevadar_year_initiated` is applied, existing imported IDs/cards survive, and no live OpenAPI schema contains `legacy_sevadar_id` or `year_initiated`.

- [ ] **Step 2: Run the backend quality and complete test gates.**

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest -q
```

Use the repository `.env.test` and `PYTEST_FAIL_ON_SKIP=1` configuration. Do not point tests at `db.sqlite3` or a development database.

- [ ] **Step 3: Run the frontend quality and build gates.**

From `apps/frontend`, after using Node `24.18.0` and npm `12.0.1`:

```bash
npm run contract:check
npm run lint
npm run typecheck
npm run test
npm run format
npm run build
```

- [ ] **Step 4: Run the real browser smoke test for the changed forms.**

Start the repository’s frontend/backend runtime through the project process manager. In a browser at a centre user session:

1. open New Sevadar and confirm the adult form does not show parent rows;
2. enter a birth year that makes the person under 14 and confirm two labelled parent rows appear without a toggle;
3. leave the first row incomplete and confirm the inline correction message and blocked save;
4. complete parent and guardian rows, add an Other emergency contact, save, reopen Edit and confirm all rows remain in the correct sections;
5. open an imported Sevadar and confirm the historical numeric ID and state-prefixed card ID are distinct from the current v2 Card ID.

Capture the rendered result at desktop and narrow laptop widths. Check keyboard focus, disabled/loading state, error copy, label contrast and that no field or helper text overflows.

- [ ] **Step 5: Review the final diff and request independent code review.**

Inspect the complete diff from `origin/main`, run a repository-wide search for stale live names, check migration downgrade code, generated contracts and fixture payloads, then request an independent reviewer. Resolve every correctness/security finding before committing. Do not commit instruction/config files or unrelated user changes.

- [ ] **Step 6: Commit the atomic implementation.**

Use the project’s Conventional Commit workflow only after all gates and review findings are clear. Keep the migration, contract, form and report changes in one coherent Sevadar UAT alignment commit unless the repository workflow requires smaller atomic commits.
