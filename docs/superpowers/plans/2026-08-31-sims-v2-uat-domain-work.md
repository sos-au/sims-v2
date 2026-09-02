# SIMS v2 UAT and domain work Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the approved Uday fixes and the validated Sangat, Sevadar, catalogue, duplicate-review and permanent-deletion behaviour without implementing allocation or placement changes.

**Architecture:** Keep FastAPI route handlers thin and put lifecycle, matching, catalogue-scope and deletion transactions in focused backend services. Use SQLModel/Alembic for the schema and existing audit/storage abstractions for durable state. Extend the existing React pages and API hooks rather than adding a second application shell. Use explicit database invariants and backend validation for every status and ownership rule.

**Tech Stack:** Python 3.14, FastAPI, SQLModel, Alembic, SQLite test database, pytest, React/Next.js, TypeScript, Vitest, ESLint, Prettier, browser smoke testing.

**Spec:** `docs/superpowers/specs/2026-08-31-sims-v2-uat-scope.md`

## Global Constraints

- Do not implement allocation or placement changes.
- Do not add a production-data migration; update v2 synthetic fixtures and tests instead.
- Every FastAPI request body uses a Pydantic or SQLModel schema with strict field ownership.
- Sangat owns identity, family, address, phone-tree and waitlist data. Sevadar owns email, birth year, current occupation, emergency contacts and Sevadar resources.
- Waitlist status is independent from full application submission.
- Active Seva and Sevadar status must remain consistent in both directions.
- Use SQLite and application code only for duplicate matching; do not add Elasticsearch or OpenSearch.
- Use British/Australian English in user-visible copy and comments.
- Preserve certificate review and manual certificate verification. Remove only live Sevadar verification.
- Use the existing storage abstraction. Do not delete files directly through ad hoc filesystem calls.
- Run focused tests after each task and the complete repository gates only at the final verification phase.
- Use a feature branch or isolated worktree before implementation. Never commit directly to `main`.

## File map

### Backend domain and schema

- Modify `apps/backend/app/models/sangat.py`: Sangat-owned fields, normalised Sangat status, gender and title values, and API schemas.
- Modify `apps/backend/app/models/sevadar.py`: Sevadar-owned email, approved Sevadar status values, removal of live verification and existing Sevadar resource relationships.
- Modify `apps/backend/app/models/seva.py`: approved assignment Role values and current Seva status behaviour.
- Modify `apps/backend/app/models/centre.py`: separate centre classification and hierarchy role constraints.
- Modify `apps/backend/app/models/seva_area.py`: parent-centre catalogue ownership and hierarchy schemas.
- Modify `apps/backend/app/models/waitlist.py`: preserve Sangat ownership and operational soft removal.
- Modify `apps/backend/app/models/role_enum.py`: permission split for global Event Type and centre-scoped Seva Area management.
- Create `apps/backend/app/models/system_setting.py`: the global duplicate threshold setting.
- Create `apps/backend/app/models/duplicate_review.py`: detailed duplicate-review audit state without storing personal values in the retained deletion event.
- Create `apps/backend/app/models/person_deletion.py`: reversible-purge operation state and non-personal deletion event data.
- Modify `apps/backend/app/models/__init__.py`: register new SQLModel tables.
- Modify `apps/backend/app/fixtures.py` and `apps/backend/fixtures/reference/legacy_configuration.json`: synthetic values, retired rows and centre-scoped catalogue seeding.
- Create migrations `0115_domain_contracts.py`, `0116_centre_catalogue_scope.py`, `0117_duplicate_review.py` and `0118_person_deletion.py`, chained in that order from the current `0114_merge_certificate_and_role_heads` head.

### Backend routes and services

- Modify `apps/backend/app/api/routes/sangat.py`: Sangat create/update, waitlist checkbox orchestration, duplicate review contract and Sangat deletion entry point.
- Modify `apps/backend/app/api/routes/sevadars.py`: Pipeline/full-application validation, Sevadar-only deletion, Active promotion and duplicate review handling.
- Modify `apps/backend/app/api/routes/seva.py` and `apps/backend/app/api/routes/sevadars.py`: central Active-Seva invariant and approved assignment roles.
- Modify `apps/backend/app/api/routes/centres.py`: centre classification/hierarchy validation and new parent/Satellite catalogue setup.
- Modify `apps/backend/app/api/routes/seva_areas.py`: centre ownership, parent-centre scope, same-Event-Type reparenting, ordering and deactivation rules.
- Modify `apps/backend/app/api/routes/events.py`: global Event Type management and inactive catalogue selection rules.
- Create `apps/backend/app/api/routes/duplicate_matching.py`: threshold read/update and complete duplicate-review submission endpoints, and register the router in the application.
- Create `apps/backend/app/api/routes/person_deletion.py`: preflight, confirmation, retry and status endpoints for staged permanent deletion.
- Modify `apps/backend/app/services/sangat_identity.py`: bounded deterministic matching, token/phonetic name comparison, threshold resolution and candidate payloads.
- Create `apps/backend/app/services/pipeline.py`: one transaction boundary for Pipeline creation/conversion, waitlist orchestration and inferred Active promotion.
- Create `apps/backend/app/services/catalogue_scope.py`: parent/Satellite catalogue resolution, cloning and hierarchy validation.
- Create `apps/backend/app/services/person_deletion.py`: deletion preflight, dependency counts, blocker reasons, staged file purge and hard-delete ordering.
- Modify `apps/backend/app/services/files.py`: reversible stage/restore/purge operations using the configured storage backend.
- Modify `apps/backend/app/services/audit_service.py` and `apps/backend/app/services/audit_registry.py`: detailed duplicate review events, non-personal deletion events and action metadata.
- Modify report services and routes: `apps/backend/app/services/compliance_report.py`, `certificate_report.py`, `sevadar_profile_pdf.py`, `sevadar_attendance_report.py`, `apps/backend/app/api/routes/reports_compliance.py`, `reports_certificate.py`, `reports_induction.py` and `reports_attendance.py`.

### Frontend

- Modify `apps/frontend/src/lib/api-types.ts` and generated contract consumers for the new fields, enums and deletion/matching payloads.
- Modify `apps/frontend/src/lib/sangat-api.ts`, `people-api.ts`, `sevadar-registration-api.ts`, `seva-api.ts`, `areas-api.ts`, `events-api.ts` and query keys for the new API contracts.
- Create `apps/frontend/src/lib/duplicate-matching-api.ts` and `apps/frontend/src/lib/person-deletion-api.ts` for the new matching and deletion contracts.
- Modify `apps/frontend/src/app/(app)/sangat/new/page.tsx` and `sangat/[sangatId]/edit/page.tsx`: waitlist-dependent Pipeline fields and duplicate review flow.
- Modify `apps/frontend/src/app/(app)/sangat/[sangatId]/page.tsx`: Sangat deletion entry point and result states.
- Modify `apps/frontend/src/app/(app)/sevadars/new/page.tsx` and `sevadars/[sevadarId]/edit/page.tsx`: complete Active requirements, Sevadar-owned contact fields, status labels and inferred Pipeline activation messaging.
- Modify `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`: Sevadar-only deletion and updated status/resource display.
- Modify `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx` and `settings/events/page.tsx`: scoped catalogue management, ordering, reparenting and deactivation blockers.
- Create `apps/frontend/src/components/sangat/duplicate-review-dialog.tsx` and `apps/frontend/src/components/person-delete-dialog.tsx` for the detailed review and deletion interactions.
- Modify report pages `apps/frontend/src/app/(app)/reports/certificates/page.tsx`, `reports/induction/page.tsx`, `reports/attendance/page.tsx` and `reports/seva/page.tsx`, plus `apps/frontend/src/lib/certificate-report-api.ts`, `compliance-api.ts`, `induction-report-api.ts`, `attendance-report-api.ts` and `seva-report-api.ts`.

### Tests

- Modify `apps/backend/app/tests/test_schema_integrity.py`, `test_fixtures.py`, `test_sangat_identity_matching.py`, `test_sevadar_registration.py`, `test_seva_assignment_integrity.py`, `test_seva_create_explicit_event.py`, `test_centre_topology.py`, `test_centre_authorisation.py`, `test_route_authz.py`, `test_events.py`, `test_sevadar_profile_export.py`, `test_certificate_report.py`, `test_compliance_report.py`, `test_sevadar_attendance_report.py`, `test_audit_service.py` and related existing tests.
- Create focused backend tests for Pipeline transitions, duplicate review persistence, deletion preflight/staging and centre-scoped catalogue behaviour.
- Modify `apps/frontend/src/app/(app)/sangat/new/page.test.tsx`, `sangat/[sangatId]/edit/page.test.tsx`, `settings/seva-areas/page.test.tsx` and the dedicated duplicate/deletion API and component tests.
- Create focused Vitest coverage for duplicate review, deletion confirmation and Pipeline activation states.

## Implementation tasks

### Task 1: Establish the approved domain contract

**Files:**
- Modify: `apps/backend/app/models/sangat.py`, `apps/backend/app/models/sevadar.py`, `apps/backend/app/models/seva.py`, `apps/backend/app/models/centre.py`, `apps/backend/app/models/role_enum.py`
- Modify: `apps/backend/app/fixtures.py`, `apps/backend/fixtures/reference/legacy_configuration.json`
- Create: `apps/backend/app/alembic/versions/0115_domain_contracts.py`
- Test: `apps/backend/app/tests/test_schema_integrity.py`, `test_fixtures.py`, `test_sevadar_registration.py`

**Interfaces:**
- Produces `Sevadar.email: str | None` as the only authoritative Sevadar email field.
- Produces `SevadarStatus` values `Active`, `Cancelled`, `On Break`, `Pipeline`, `Closed`, `Blocked`.
- Produces Sangat status values `ACTIVE`, `INACTIVE`, `LEFT_COUNTRY`, `OPTOUT`, `MOVED_INTERSTATE`, `UNREACHABLE_BY_PHONE`.
- Produces gender values `MALE`, `FEMALE` and title values `MR`, `MRS`, `MS`, `OTHER`.
- Produces the 12 approved Seva assignment roles and keeps Seva status values unchanged.
- Removes Sangat `email`, `birth_year` and `current_occupation`; removes Sevadar `verified` and `last_verified_at`.
- Keeps certificate review and manual certificate verification fields.

- [ ] **Step 1: Write failing contract tests.**

```python
def test_live_domain_values_match_approved_contract():
    assert {value.value for value in SevadarStatus} == {
        "Active", "Cancelled", "On Break", "Pipeline", "Closed", "Blocked",
    }
    assert {value.value for value in GenderEnum} == {"MALE", "FEMALE"}
    assert {value.value for value in TitleEnum} == {"MR", "MRS", "MS", "OTHER"}
    assert {value.value for value in SevaRole} == {
        "SEVADAR", "HEAD_SEVADAR", "SECOND_INCHARGE", "RELIEF_SEVADAR",
        "ASSISTANT_SECRETARY", "TREASURER", "CONVENOR", "SECRETARY",
        "NATIONAL_TREASURER", "CHAIRMAN", "REPRESENTATIVE", "THIRD_INCHARGE",
    }


def test_person_schema_does_not_expose_sevadar_owned_fields():
    assert {"email", "birth_year", "current_occupation"}.isdisjoint(
        SangatCreate2.model_fields
    )
    assert "email" in SevadarRegister.model_fields
```

- [ ] **Step 2: Run focused tests and verify they fail against the current contract.**

Run: `uv run pytest app/tests/test_schema_integrity.py app/tests/test_sevadar_registration.py -q`

Expected: failures identify the old enum values and the old Sangat field ownership.

- [ ] **Step 3: Apply the model and fixture contract.**

Remove the three Sangat-owned field declarations and their request/response fields. Add `email` to `Sevadar` and all Sevadar request/response schemas. Replace the status, gender, title and role values. Remove live Sevadar verification fields from models, schemas, fixtures and profile payloads. Remove `Master Tour Only`, `External Contractor`, Skill Type and Verification Status rows from the v2 legacy reference fixture. Update every synthetic row to use valid values.

- [ ] **Step 4: Add the fresh-schema migration.**

Create `0115_domain_contracts.py` with `down_revision = "0114_merge_certificate_and_role_heads"`. Rebuild the affected SQLite enum/check constraints, add `sevadar.email`, remove the three Sangat columns and the two Sevadar verification columns, and remove obsolete role/reference rows from the seeded v2 data. Do not write a production-data conversion path; the test database is rebuilt from the revised schema and fixtures.

- [ ] **Step 5: Run focused tests and contract generation.**

Run: `uv run pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_sevadar_registration.py -q`

Run: `uv run python scripts/verify_api_contract.py`

Expected: PASS with no old enum values or removed fields in the OpenAPI contract.

- [ ] **Step 6: Commit the atomic domain-contract change using `/caveman-commit`.**

### Task 2: Implement centre topology and editable catalogue ownership

**Files:**
- Modify: `apps/backend/app/models/centre.py`, `apps/backend/app/models/seva_area.py`, `apps/backend/app/models/role_enum.py`
- Modify: `apps/backend/app/api/routes/centres.py`, `apps/backend/app/api/routes/seva_areas.py`, `apps/backend/app/api/routes/events.py`
- Create: `apps/backend/app/services/catalogue_scope.py`
- Modify: `apps/backend/app/fixtures.py`
- Create: `apps/backend/app/alembic/versions/0116_centre_catalogue_scope.py`
- Test: `apps/backend/app/tests/test_centre_topology.py`, `test_centre_authorisation.py`, `test_events.py`, `test_seva_area_default_leaf.py`
- Modify: `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx`, `settings/events/page.tsx`, `apps/frontend/src/lib/areas-api.ts`, `events-api.ts`

**Interfaces:**
- `Centre` exposes separate `classification` and `hierarchy_role` values.
- `resolve_catalogue_centre(db, centre_id) -> str` returns the parent centre for a Satellite and the same centre for a parent.
- `validate_centre_topology(db, classification, hierarchy_role, parent_centre_id) -> None` rejects Construction Site hierarchy and invalid parent types.
- `clone_parent_catalogue(db, source_parent_id, target_parent_id, actor_id) -> None` copies the current source tree with immutable codes within the new parent scope.
- Event Type edits require National Admin scope. Seva Area edits require Centre Admin scope or National Admin override.

- [ ] **Step 1: Write failing topology and catalogue tests.**

```python
def test_construction_site_has_no_hierarchy_or_parent(client, centre_admin):
    response = create_centre(
        client,
        centre_admin,
        classification="CONSTRUCTION_SITE",
        hierarchy_role="PARENT",
    )
    assert response.status_code == 422


def test_satellite_uses_parent_catalogue_without_duplicate_scope(db, parent, satellite):
    assert resolve_catalogue_centre(db, satellite.id) == parent.id


def test_centre_admin_cannot_edit_another_parent_catalogue(client, centre_admin):
    response = client.patch("/api/v1/seva-areas/area-2", json={"name": "Changed"})
    assert response.status_code == 403
```

- [ ] **Step 2: Run focused tests and verify failures.**

Run: `uv run pytest app/tests/test_centre_topology.py app/tests/test_centre_authorisation.py app/tests/test_seva_area_default_leaf.py -q`

Expected: failures show the old combined `CentreType` and global Seva Area assumptions.

- [ ] **Step 3: Implement centre classification and hierarchy validation.**

Replace the combined parent/Satellite field with classification plus nullable hierarchy role. Enforce these cases in the request schema and route: Construction Site has no hierarchy role or parent; Satsang parent has no parent; Satsang Satellite has a Satsang parent. Keep the existing parent-centre topology checks and expose human-readable UI labels.

- [ ] **Step 4: Add parent-centre catalogue ownership.**

Add required parent-centre ownership to Seva Area nodes and scope machine-code uniqueness to that parent catalogue. Resolve Satellites to their parent catalogue for reads and writes. Reject parent changes across Event Types and reject invalid depth transitions. Add sibling ordering data and endpoints for reorder/reparent operations. Keep machine codes immutable and update only display names on rename.

- [ ] **Step 5: Implement seeding and new-centre setup.**

For each existing parent centre in the test database, seed an independent Seva Area tree from that parent’s current operational catalogue dataset represented by its synthetic fixture. When creating a Satellite, link it to the selected parent catalogue. When creating a parent, require an existing parent source and clone its current catalogue. Do not introduce a global default catalogue.

- [ ] **Step 6: Implement catalogue permissions and inactive behaviour.**

Add the global Event Type management permission for National Admin. Keep Seva Area editing available to Centre Admin within the parent centre and to National Admin across centres. Block deactivation while active descendants remain. Keep inactive values in historical reads and reports but exclude them from new-entry selectors.

- [ ] **Step 7: Update settings UI and frontend API types.**

Show the parent catalogue context for Satellite data without presenting a Satellite admin or separate catalogue. Add reorder/reparent controls with same-Event-Type validation, immutable-code display, deactivation blockers and current/inactive labels. Event Type edits appear only to National Admin.

- [ ] **Step 8: Run focused backend/frontend tests.**

Run: `uv run pytest app/tests/test_centre_topology.py app/tests/test_centre_authorisation.py app/tests/test_events.py app/tests/test_seva_area_default_leaf.py -q`

Run from `apps/frontend`: `npm test -- --run src/app/\(app\)/settings/seva-areas/page.test.tsx`

Expected: PASS with parent/Satellite scope, permission and catalogue history behaviour covered.

- [ ] **Step 9: Commit the atomic centre/catalogue change using `/caveman-commit`.**

### Task 3: Implement Sangat waitlist and Pipeline lifecycle

**Files:**
- Create: `apps/backend/app/services/pipeline.py`
- Modify: `apps/backend/app/api/routes/sangat.py`, `apps/backend/app/api/routes/sevadars.py`
- Modify: `apps/backend/app/models/sangat.py`, `apps/backend/app/models/sevadar.py`, `apps/backend/app/models/waitlist.py`
- Modify: `apps/frontend/src/app/(app)/sangat/new/page.tsx`, `sangat/[sangatId]/edit/page.tsx`, `sevadars/new/page.tsx`, `sevadars/[sevadarId]/edit/page.tsx`, `sevadars/[sevadarId]/page.tsx`
- Modify: `apps/frontend/src/lib/sangat-api.ts`, `people-api.ts`, `sevadar-registration-api.ts`, `query-keys.ts`
- Test: create focused backend Pipeline tests and modify `test_sevadar_registration.py`, `test_waitlist_contact_preference.py`, `apps/frontend/src/app/(app)/sangat/new/page.test.tsx`, `sangat/[sangatId]/edit/page.test.tsx`

**Interfaces:**
- `create_pipeline_for_sangat(db, sangat_id, centre_id, birth_year, occupation, email, actor_id) -> Sevadar` creates one Pipeline record and never auto-activates during waitlist creation.
- `apply_waitlist_checkbox(db, sangat_id, centre_id, on_waitlist, pipeline_fields, actor_id) -> WaitlistResult` changes only the default `SATSANG` waitlist and applies the existing-Sevadar rules.
- `is_full_application_complete(db, sevadar_id) -> bool` checks centre, title, gender, first name, family name, birth year, current occupation, mobile, email and the under-14 parent/guardian condition.
- `promote_pipeline_if_complete(db, sevadar_id, actor_id) -> bool` changes only `Pipeline` to `Active` after a later update.

- [ ] **Step 1: Write failing lifecycle tests.**

```python
def test_waitlist_creation_creates_pipeline_with_only_three_sevadar_fields(client):
    response = create_sangat(client, on_waitlist=True, birth_year=1990,
                             current_occupation="Engineer", email="a@example.com")
    assert response.status_code == 201
    sevadar = load_sevadar_for_sangat(response.json()["id"])
    assert sevadar.status == "Pipeline"
    assert sevadar.birth_year == 1990
    assert sevadar.current_occupation == "Engineer"
    assert sevadar.email == "a@example.com"
    assert sevadar.induction_completed is False


def test_pipeline_does_not_activate_during_waitlist_creation(client):
    response = create_sangat(client, on_waitlist=True, complete_application=True)
    assert response.json()["sevadar"]["status"] == "Pipeline"


def test_complete_pipeline_update_promotes_to_active(client):
    sevadar = create_pipeline_fixture()
    response = update_sevadar(client, sevadar.id, complete_application_fields())
    assert response.status_code == 200
    assert response.json()["status"] == "Active"


def test_unchecking_waitlist_retains_pipeline_and_only_removes_satsang_entry(client):
    person = create_pipeline_fixture()
    clear_waitlist(client, person.sangat_id)
    assert load_sevadar(person.sevadar_id).status == "Pipeline"
    assert default_waitlist_entry(person.sangat_id).deleted_at is not None
    assert other_waitlist_entry(person.sangat_id).deleted_at is None
```

- [ ] **Step 2: Run focused tests and verify failures.**

Run: `uv run pytest app/tests/test_sevadar_registration.py app/tests/test_waitlist_contact_preference.py -q`

Expected: failures show missing Pipeline creation, field ownership and status transition behaviour.

- [ ] **Step 3: Move ownership and update request schemas.**

Remove email, birth year and current occupation from Sangat request/response models and route SQL. Add Sevadar email to detail, register and update schemas. Show the three fields only when the default waitlist checkbox is selected in Sangat forms. Keep normal Sangat validation unchanged except for the waitlist-specific required fields.

- [ ] **Step 4: Implement the transaction service.**

Create one service that handles new Sangat waitlist creation, existing Sangat conversion, existing Sevadar conversion and the default waitlist reactivation. For a person with active Seva, retain the existing status. For a person without active Seva, require the three Pipeline fields, reject `Blocked`, set the status to `Pipeline` and show the approved outcome message. Do not touch other waitlist types.

- [ ] **Step 5: Implement inferred completion and direct Active creation.**

On a later Sevadar update, evaluate the complete required field set. Promote only a Pipeline record when complete. Direct full application creation requires the same fields and creates Active. Keep alternative phone, initiation details, previous occupation, languages, certificates and non-parent emergency contacts optional. Require a parent/guardian contact for under-14 records.

- [ ] **Step 6: Update the frontend lifecycle copy and forms.**

Add explicit Pipeline outcome messages, missing-field validation and Active promotion feedback. Ensure waitlist activation leaves status unchanged. Do not present a draft/final flag because the approved workflow infers completion from the required fields.

- [ ] **Step 7: Run focused tests.**

Run: `uv run pytest app/tests/test_sevadar_registration.py app/tests/test_waitlist_contact_preference.py -q`

Run from `apps/frontend`: `npm test -- --run src/app/\(app\)/sangat/new/page.test.tsx src/app/\(app\)/sangat/\[sangatId\]/edit/page.test.tsx`

Expected: PASS for new Pipeline, existing conversion, reactivation, direct Active creation and inferred activation.

- [ ] **Step 8: Commit the atomic Pipeline lifecycle change using `/caveman-commit`.**

### Task 4: Enforce Active-Seva integrity and replace assignment roles

**Files:**
- Modify: `apps/backend/app/models/seva.py`, `apps/backend/app/services/seva_service.py`
- Modify: `apps/backend/app/api/routes/sevadars.py` and `apps/backend/app/api/routes/seva.py` for every active-Seva creation or activation path
- Modify: `apps/frontend/src/components/sevadars/seva-dialog.tsx`, `apps/frontend/src/components/rotation/board.tsx`, `apps/frontend/src/components/primitives.tsx` and `apps/frontend/src/app/(app)/reports/seva/page.tsx`
- Test: `apps/backend/app/tests/test_seva_assignment_integrity.py`, `test_seva_create_explicit_event.py`, and focused frontend Seva and rotation role tests

**Interfaces:**
- `assert_sevadar_active_for_seva(db, sevadar_id) -> None` raises a domain error unless the linked Sevadar status is `Active`.
- `assert_no_active_seva_before_status_change(db, sevadar_id, target_status) -> None` rejects non-Active status changes when active Seva exists.
- `SevaRole` exposes only the approved 12 assignment role codes.

- [ ] **Step 1: Write failing invariant tests.**

```python
def test_cannot_create_active_seva_for_pipeline_sevadar(client, pipeline_sevadar):
    response = create_seva(client, pipeline_sevadar.id, status="ACTIVE")
    assert response.status_code == 422
    assert "Active Sevadar" in response.json()["detail"]


def test_cannot_demote_sevadar_with_active_seva(client, active_sevadar):
    response = update_sevadar(client, active_sevadar.id, status="On Break")
    assert response.status_code == 422
    assert "active Seva" in response.json()["detail"]


def test_active_seva_is_allowed_for_active_sevadar(client, active_sevadar):
    response = create_seva(client, active_sevadar.id, status="ACTIVE")
    assert response.status_code == 201
```

- [ ] **Step 2: Run focused tests and verify failures.**

Run: `uv run pytest app/tests/test_seva_assignment_integrity.py app/tests/test_seva_create_explicit_event.py app/tests/test_qr_credentials.py -q`

Expected: the old code permits at least one invalid direction and still accepts retired assignment roles.

- [ ] **Step 3: Implement the central guard.**

Call the guard in every v2 active-Seva creation/activation path, including route helpers used by QR or attendance flows. Call the reverse guard before any Sevadar status update. Do not change an inconsistent record automatically; reject the operation and tell the operator to correct the Sevadar status before adding active Seva.

- [ ] **Step 4: Replace role values and update selectors.**

Use the approved 12 codes in the model, API schemas, fixture assignments, reports and frontend selectors. Preserve existing assignment references in synthetic data by changing fixture values to valid approved roles. Keep role labels human-readable.

- [ ] **Step 5: Run focused tests and commit.**

Run: `uv run pytest app/tests/test_seva_assignment_integrity.py app/tests/test_seva_create_explicit_event.py app/tests/test_qr_credentials.py -q`

Run from `apps/frontend`: `npm test -- --run src/components/sevadars/seva-dialog.test.tsx`

Expected: PASS. Commit with `/caveman-commit`.

### Task 5: Build deterministic duplicate matching and review

**Files:**
- Modify: `apps/backend/app/services/sangat_identity.py`, `apps/backend/app/api/routes/sangat.py`, `apps/backend/app/api/routes/sevadars.py`
- Create: `apps/backend/app/models/system_setting.py`, `apps/backend/app/models/duplicate_review.py`, `apps/backend/app/api/routes/duplicate_matching.py`
- Create: `apps/backend/app/alembic/versions/0117_duplicate_review.py`
- Modify: `apps/backend/app/services/audit_service.py`, `audit_registry.py`
- Create: `apps/frontend/src/lib/duplicate-matching-api.ts`, `apps/frontend/src/components/sangat/duplicate-review-dialog.tsx`
- Modify: Sangat creation pages and API hooks
- Test: modify `apps/backend/app/tests/test_sangat_identity_matching.py`; create duplicate review tests and frontend dialog/API tests

**Interfaces:**
- `normalise_match_value(value, kind) -> str` applies whitespace, case, punctuation, email and Australian phone normalisation.
- `score_candidate(submitted, candidate) -> DuplicateScore` returns an integer 0–100 and reason codes.
- `find_duplicate_candidates(db, submitted, exclude_sangat_id=None) -> list[DuplicateCandidate]` searches all centres, all statuses and all non-deleted Sangat records with a bounded result set.
- `effective_duplicate_threshold(db, centre_id) -> int` returns the centre override or global default.
- `record_duplicate_review(db, review_input, actor_id) -> DuplicateReview` stores candidate ids, score, action and field decisions.

- [ ] **Step 1: Write failing synthetic matching tests.**

```python
@pytest.mark.parametrize(
    ("submitted", "candidate", "expected_high"),
    [
        ({"name": "Kuljit Singh", "mobile": "0412 345 678"},
         {"name": "Kuljeet Singh", "mobile": "0412345678"}, True),
        ({"name": "Asha Singh", "mobile": "0412345678"},
         {"name": "Other Person", "mobile": "0412345678"}, False),
    ],
)
def test_high_match_requires_name_and_contact(submitted, candidate, expected_high):
    score = score_candidate(submitted, candidate)
    assert score.is_high == expected_high


def test_centre_threshold_overrides_global(db, centre):
    set_global_threshold(db, 80)
    centre.duplicate_match_threshold = 65
    assert effective_duplicate_threshold(db, centre.id) == 65
```

- [ ] **Step 2: Run existing and new matching tests and verify failures.**

Run: `uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py -q`

Expected: failures identify missing suburb/emergency-contact comparison, threshold storage and review persistence.

- [ ] **Step 3: Implement bounded deterministic scoring.**

Keep the existing application-code/SQLite approach. Add normalised mobile and email weights, token-aware name comparison, synthetic phonetic method evaluation and supporting suburb/emergency-contact comparison. Evaluate at least Soundex, Metaphone and Double Metaphone against the synthetic spelling and false-positive cases, then retain the method with the best deterministic result. Do not include real legacy names in fixtures or logs. Return score and reason codes, never a calibrated probability.

- [ ] **Step 4: Add threshold configuration.**

Store the global threshold as an integer 0–100 setting. Store a nullable centre override. Add read/update endpoints with Centre Admin local scope, National Admin global/any-centre scope and National Viewer read-only scope. Audit threshold changes without storing personal data.

- [ ] **Step 5: Add live and authoritative review flow.**

Extend live candidate requests with the available suburb, emergency-contact and Pipeline email values. Keep the final create transaction authoritative: rerun matching, verify the selected candidate and score, then either resolve to the existing person or create a separate person. Apply per-field decisions without automatic overwrite. Resolve emergency contacts per contact. Return all candidate comparison fields and score.

- [ ] **Step 6: Persist complete review decisions.**

Create the duplicate review table and audit action with operator, timestamp, candidates, score, action, field decisions and result. Delete detailed review rows linked to a permanently deleted person; preserve only the approved non-personal deletion event.

- [ ] **Step 7: Implement the frontend review dialog.**

Show full comparison fields: name, centre, mobile, email, suburb, emergency contacts and score. Provide Use existing and Confirm separate actions. Use-existing opens the review with Keep existing, Use submitted and Leave unchanged for each field, plus per-contact decisions. The final submit must show the authoritative result or a changed-candidate conflict.

- [ ] **Step 8: Run focused tests and commit.**

Run: `uv run pytest app/tests/test_sangat_identity_matching.py app/tests/test_duplicate_review.py app/tests/test_route_authz.py -q`

Run from `apps/frontend`: `npm test -- --run src/components/sangat/duplicate-review-dialog.test.tsx src/lib/duplicate-matching-api.test.tsx`

Expected: PASS with thresholds, false-positive guard, review decisions and final recheck covered. Commit with `/caveman-commit`.

### Task 6: Implement permanent person deletion with staged file purge

**Files:**
- Create: `apps/backend/app/services/person_deletion.py`, `apps/backend/app/api/routes/person_deletion.py`, `apps/backend/app/models/person_deletion.py`
- Create: `apps/backend/app/alembic/versions/0118_person_deletion.py`
- Modify: `apps/backend/app/models/sangat.py`, `sevadar.py`, `waitlist.py`, `family.py`, `file.py`, `id_card.py`, `attendance.py`, `audit_log.py`
- Modify: `apps/backend/app/services/files.py`, `audit_service.py`, `audit_registry.py`
- Modify: Sangat and Sevadar routes and profile pages
- Create: `apps/frontend/src/lib/person-deletion-api.ts`, `apps/frontend/src/components/person-delete-dialog.tsx`
- Test: create `test_person_deletion.py`; modify `test_route_authz.py`, `test_audit_service.py`, `test_id_cards_register.py`, `test_operational_placement.py`, `test_seva_assignment_integrity.py`

**Interfaces:**
- `preflight_person_deletion(db, subject_type, subject_id, actor_id) -> PersonDeletionPreflight` returns grouped deletable counts, expandable details, blockers and required confirmations.
- `stage_person_files(db, subject_type, subject_id, operation_id) -> None` moves all selected stored objects to reversible staging and records only bounded storage keys.
- `commit_person_deletion(db, preflight, operation_id) -> None` hard-deletes the selected Sangat or Sevadar graph in foreign-key order and writes the non-personal event.
- `purge_staged_files(operation_id) -> None` permanently purges staged objects and marks the operation complete.
- `retry_person_deletion_purge(operation_id, actor_id) -> None` retries only a committed operation whose physical purge failed.

- [ ] **Step 1: Write failing deletion tests.**

```python
def test_sevadar_delete_retains_sangat_waitlist(client, active_sevadar):
    response = delete_sevadar(client, active_sevadar.id, confirmed=True)
    assert response.status_code == 200
    assert load_sangat(active_sevadar.sangat_id) is not None
    assert load_waitlist_entry(active_sevadar.sangat_id) is not None
    assert load_sevadar(active_sevadar.id) is None
    assert load_emergency_contacts(active_sevadar.id) == []


def test_sangat_delete_blocks_active_seva(client, sangat_with_active_seva):
    response = preflight_sangat_delete(client, sangat_with_active_seva.id)
    assert response.status_code == 200
    assert any(item.code == "ACTIVE_SEVA" for item in response.json()["blockers"])


def test_failed_file_purge_returns_retryable_operation(client, person_with_file, storage):
    storage.fail_purge = True
    response = delete_person(client, person_with_file.id, confirmed=True)
    assert response.status_code == 503
    operation = load_deletion_operation(response.json()["operation_id"])
    assert operation.status == "DB_COMMITTED_PENDING_PURGE"
```

- [ ] **Step 2: Run focused tests and verify failures.**

Run: `uv run pytest app/tests/test_person_deletion.py app/tests/test_route_authz.py app/tests/test_audit_service.py -q`

Expected: failures identify missing hard-delete ownership, preflight blockers and staged purge state.

- [ ] **Step 3: Remove person-level soft-delete paths.**

Remove Sangat and Sevadar `deleted_at` fields and all filters that treat those person rows as recoverable. Retain WaitlistEntry operational soft removal, including removed status/history. Ensure explicit person deletion hard-deletes all selected child rows, including previously soft-deleted child rows.

- [ ] **Step 4: Implement preflight and permissions.**

Allow only Centre Admin and National Admin. Centre Admin scope is local. Resolve cross-centre high-likelihood duplicate candidates before deletion; create a National Admin review request and block local deletion when found. Return grouped counts and expandable details for files, emergency contacts, certificates, languages, ID cards, attendance, audit rows, waitlist data, family membership and Seva resources. Return explicit blockers for active Seva and active placement. Require confirmations for active Sevadar, attendance, qualifying waitlist and ID cards. Apply the configurable 90-day card-attendance window. If the physical card is not returned, block deletion.

- [ ] **Step 5: Implement Sangat and Sevadar ownership-specific delete graphs.**

For Sevadar-only deletion, delete Sevadar resources, emergency contacts, certificates, languages, cards, profile files, Pipeline fields and detailed linked audit/review rows. Retain Sangat, family, addresses, phone-tree files and waitlist data. For Sangat deletion, delete the complete Sangat graph, linked Sevadar graph and Sangat-owned waitlist graph. Remove an empty family after its final member is deleted.

- [ ] **Step 6: Implement reversible staging and retry.**

Before SQLite commit, stage all selected physical objects through the storage abstraction. If staging fails, restore staged objects and roll back. Commit the hard-delete transaction and store only non-personal operation state. Purge staged objects. If purge fails, return a retryable error, keep the operation at `DB_COMMITTED_PENDING_PURGE`, and expose a retry endpoint. Mark completion only after purge succeeds. Store optional controlled reason code, actor, timestamp, centre, deletion type and grouped counts in the non-personal event. Do not store names, contact details or original person identifiers.

- [ ] **Step 7: Add profile deletion dialogs and handoff states.**

Expose separate actions on Sangat and Sevadar profiles. Show grouped counts, expandable details, blockers, confirmations, physical-card return question, optional controlled reason and National Admin review-request result. Never provide role elevation or impersonation. Show retry state when database deletion succeeded but physical purge failed.

- [ ] **Step 8: Run focused tests and commit.**

Run: `uv run pytest app/tests/test_person_deletion.py app/tests/test_route_authz.py app/tests/test_audit_service.py app/tests/test_id_cards_register.py app/tests/test_operational_placement.py app/tests/test_seva_assignment_integrity.py -q`

Run from `apps/frontend`: `npm test -- --run src/components/person-delete-dialog.test.tsx`

Expected: PASS for both deletion entry points, ownership graphs, blockers, audit privacy, file staging and retry. Commit with `/caveman-commit`.

### Task 7: Complete the eleven Uday fixes

**Files:**
- Modify: `apps/backend/app/services/compliance_report.py`, `certificate_report.py`, `sevadar_profile_pdf.py`, `sevadar_attendance_report.py`, `apps/backend/app/api/routes/reports_compliance.py`, `reports_certificate.py`, `reports_induction.py` and `reports_attendance.py`.
- Modify: `apps/frontend/src/app/(app)/reports/certificates/page.tsx`, `reports/induction/page.tsx`, `reports/attendance/page.tsx`, `reports/seva/page.tsx`, shared filter components and export hooks.
- Modify: `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`, `sangat/[sangatId]/page.tsx`, `sangat/[sangatId]/edit/page.tsx`, and `settings/activity-log/page.tsx`.
- Test: `apps/backend/app/tests/test_certificate_report.py`, `test_compliance_report.py`, `test_sevadar_profile_export.py`, `test_sevadar_attendance_report.py`, existing Sangat/family tests and focused frontend tests.

**Interfaces:**
- Compliance and certificate report rows and exports include centre identifiers.
- Profile PDF includes expired certificate rows.
- Attendance export applies the same search predicate as the visible report.
- Email is displayed and edited only as Sevadar-owned data.
- Clear All resets every active filter and page state.
- Legacy ID label uses the approved wording.
- G4/G5 ownership and migration fixes use the revised model ownership.
- Relevant experience is exposed with the existing Sevadar report/profile contract.
- Family name is present and validated in the approved full-application fields.

- [ ] **Step 1: Add failing regression tests for each Uday item.**

```python
def test_certificate_export_contains_centre_identifier(report_client):
    row = report_client.export_certificate_report()[0]
    assert row["centre_id"] == "centre-1"


def test_profile_pdf_contains_expired_certificate(profile_input):
    pdf = render_sevadar_profile_pdf(profile_input_with_expired_certificate())
    assert b"Expired" in pdf


def test_attendance_export_applies_search(report_client):
    rows = report_client.export_attendance(search="Kuljit")
    assert all("Kuljit" in row["name"] for row in rows)
```

- [ ] **Step 2: Run the focused regression tests and verify each failure.**

Run: `uv run pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_sevadar_profile_export.py app/tests/test_sevadar_attendance_report.py -q`

Expected: only the approved Uday regressions fail before implementation.

- [ ] **Step 3: Implement the backend report and ownership fixes.**

Add centre IDs to report query projections and serializers. Include expired certificates in the PDF data selection. Apply the search predicate to the attendance export query. Remove duplicate email ownership paths and update the G4/G5 ownership and migration paths to use Sevadar email and fields. Add relevant experience and family-name validation to the shared schemas.

- [ ] **Step 4: Implement the frontend fixes.**

Update report columns and filters, reset all filter state in Clear All, use the approved legacy ID label, and render family name/relevant experience through the revised APIs. Keep the new Pipeline and deletion flows consistent with these pages.

- [ ] **Step 5: Run focused tests and commit.**

Run: `uv run pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_sevadar_profile_export.py app/tests/test_sevadar_attendance_report.py -q`

Run from `apps/frontend`: `npm test -- --run src/app/\(app\)/sangat/new/page.test.tsx src/app/\(app\)/sangat/\[sangatId\]/edit/page.test.tsx`

Expected: PASS. Commit with `/caveman-commit`.

### Task 8: Apply visual and interaction polish

**Files:**
- Modify the duplicate review dialog, person deletion dialog, Pipeline forms and catalogue settings pages from Tasks 2, 3, 5 and 6.
- Modify shared styles only where the actual changed surfaces need consistent spacing, focus, error and responsive behaviour.
- Test: browser smoke flows and focused Vitest components.

**Interfaces:**
- All error states expose a next action.
- Destructive actions require clear confirmation and never rely on browser `window.confirm` for the detailed workflow.
- Keyboard focus remains visible in dialogs and catalogue controls.

- [ ] **Step 1: Run the changed frontend test set before visual work.**

Run from `apps/frontend`: `npm test -- --run`

Expected: any failures are recorded against changed behaviour before visual adjustment.

- [ ] **Step 2: Use the Impeccable review criteria on the actual surfaces.**

Review Sangat waitlist creation, duplicate comparison, Sevadar Pipeline/Active update, both deletion dialogs, parent/Satellite catalogue settings and inactive-node states. Fix only visual or interaction defects in the approved flows: hierarchy, copy, field grouping, error visibility, responsive layout and keyboard behaviour.

- [ ] **Step 3: Run browser smoke flows.**

Launch the frontend and backend through the repository’s supported runtime. Exercise:

1. create a Sangat family member without waitlist;
2. create a Sangat family member with waitlist and three Pipeline fields;
3. clear and recheck the waitlist;
4. complete a Pipeline record and observe Active promotion;
5. attempt invalid active-Seva/status operations;
6. review a high-likelihood duplicate and choose each resolution;
7. preflight and cancel both deletion entry points;
8. exercise a National Admin review handoff;
9. edit parent catalogue and view it through a Satellite centre context;
10. deactivate a catalogue node with descendants and observe the blocker.

Expected: each flow shows the approved result, scope, blocker or next action.

- [ ] **Step 4: Commit visual changes with `/caveman-commit`.**

### Task 9: Complete contract, quality and full behavioural verification

**Files:**
- Modify only generated contract artefacts or tests required by verified API changes.
- Update `docs/superpowers/specs/2026-08-31-sims-v2-uat-scope.md` only if an approved requirement changes during implementation.

- [ ] **Step 1: Regenerate and verify the API contract.**

Run from repository root: `uv run python scripts/verify_api_contract.py`

Expected: OpenAPI schemas contain the new ownership, enum, matching, catalogue and deletion contracts without removed fields.

- [ ] **Step 2: Run backend quality and tests.**

Run from `apps/backend`:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest app/tests -q
```

Run the disposable database and schema checks required by CI. Expected: zero lint/type errors, full pytest pass, isolated SQLite database and one migration head.

- [ ] **Step 3: Run frontend quality and tests.**

Run from `apps/frontend`:

```bash
npm run contract:check
npm run lint
npm run typecheck
npm test -- --run
npm run format
npm run build
```

Expected: all commands pass and the production build includes the changed routes.

- [ ] **Step 4: Run repository documentation and schema checks.**

Run from repository root:

```bash
uv run python scripts/validate_docs.py docs
uv run python scripts/validate_schema_refs.py
```

Expected: the approved specification and generated references pass validation.

- [ ] **Step 5: Review the complete diff and run the final browser smoke pass.**

Check that no allocation or placement files changed, no personal duplicate/deletion values remain in retained non-personal events, no guardrail files changed, and no old enum/field references remain. Repeat the changed browser flows after all quality gates pass.

- [ ] **Step 6: Create the final atomic integration commit using `/caveman-commit`.**

- [ ] **Step 7: Follow `REPO_GOVERNANCE.md` before any push.**

Fetch and merge the latest `origin/main`, resolve conflicts, rerun the required CI-equivalent gates, inspect sensitive files, then push the feature branch and create the reviewed pull request. Do not push directly to `main`.
