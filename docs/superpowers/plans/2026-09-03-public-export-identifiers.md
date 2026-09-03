# Public Export Identifiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure every report and export shows only human references or full names and never exposes an internal UUID in downloaded content, filenames, response headers or visible UI text.

**Architecture:** Keep UUIDs for database joins, request filters, route navigation and server-side audit records. Add one small presentation module that resolves UUIDs to public labels, then convert each export at its serialization boundary. Keep internal audit scope separate from public filter metadata. Add one reusable response assertion and apply it to every downloadable endpoint.

**Tech Stack:** Python 3.14, FastAPI, SQLModel, SQLite, React/Next.js, Vitest, pytest, CSV, openpyxl and ZIP archives.

**Spec:** `docs/superpowers/specs/2026-09-03-public-export-identifiers-design.md`

## Global Constraints

- SQLite is the only release database. Do not add database portability or other SQL-dialect work.
- Do not alter database schemas, migrations or primary-key strategy.
- Do not rename UUID request parameters, route parameters or JSON fields used only as non-rendered navigation and mutation keys.
- Change frontend code only when a report/export surface renders a UUID or consumes a UUID download header.
- Execute on a clean feature worktree. If a target file has unrelated edits, preserve them and stage only this plan's hunks.
- Internal UUIDs may remain in database state, SQL predicates, request and route parameters, server-side audit records and non-rendered frontend state.
- Internal UUIDs must not appear in downloadable bytes, filenames, archive member names, CSV metadata, JSON manifests, public response headers, UI text, toasts, errors or visible fallbacks.
- Use `Centre.name`, never `Centre.code`, state codes or abbreviations, for user-facing centre values.
- Resolve known entities to their full names or current human references. Use `Unavailable` when resolution fails. Never fall back to the UUID.
- Remove redundant exported ID columns when no established human reference exists. Do not invent new persisted identifiers in this change.
- Keep checksums, selection revision hashes, timestamps, classifications, limits and row/file counts. Keep ID-card batch numbers. Do not expose UUID generation IDs or UUID batch IDs.
- Use Australian/British English in code comments, tests and user-facing text.
- Do not change general `/api/v1/files` evidence downloads.

---

### Task 1: Add public export label and assertion helpers

**Files:**
- Create: `apps/backend/app/services/export_presentation.py`
- Create: `apps/backend/app/tests/export_assertions.py`
- Create: `apps/backend/app/tests/test_export_presentation.py`

**Interfaces:**
- Produces: `centre_name(db, centre_id) -> str | None`
- Produces: `centre_scope(db, centre_ids) -> str | list[str]`
- Produces: `event_name(db, event_id) -> str | None`
- Produces: `seva_area_path(db, seva_area_id) -> str | None`
- Produces: `certificate_type_name(db, certificate_type_id) -> str | None`
- Produces: `waitlist_type_name(db, waitlist_type_id) -> str | None`
- Produces: `user_name(db, user_id) -> str | None`
- Produces: `sevadar_reference(db, sevadar_id) -> str | None`
- Produces: `public_export_headers(result, *, include_filter_scope=True) -> dict[str, str]`
- Produces test helper: `assert_no_uuid_in_download(response) -> None`

- [ ] **Step 1: Write failing label tests**

Create SQLite fixtures with UUID primary keys and full labels such as `Melbourne Regional Centre`, `Weekly Satsang`, `Property`, `Kitchen` and `Dishwash`. Add these tests:

```python
def test_centre_scope_uses_full_names(session: Session) -> None:
    centre = Centre(name="Melbourne Regional Centre", code="MEL", state="VIC")
    session.add(centre)
    session.commit()

    assert centre_scope(session, None) == "All centres"
    assert centre_scope(session, {centre.id}) == ["Melbourne Regional Centre"]
    assert centre_name(session, centre.id) == "Melbourne Regional Centre"


def test_seva_area_path_uses_full_hierarchy(session: Session) -> None:
    category, area, leaf = make_three_level_area(session)

    assert seva_area_path(session, leaf.id) == "Property / Kitchen / Dishwash"


def test_missing_labels_never_echo_uuid(session: Session) -> None:
    missing = "11111111-1111-4111-8111-111111111111"

    assert centre_name(session, missing) == "Unavailable"
    assert event_name(session, missing) == "Unavailable"
    assert seva_area_path(session, missing) == "Unavailable"
```

- [ ] **Step 2: Run the tests and confirm the missing module failure**

Run:

```bash
cd apps/backend
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_export_presentation.py -q
```

Expected: collection fails because `app.services.export_presentation` does not exist.

- [ ] **Step 3: Implement bounded label resolution**

Implement `export_presentation.py` with direct SQLModel lookups. Traverse at most three seva-area levels; do not recurse.

```python
UNAVAILABLE = "Unavailable"


def centre_name(db: Session, centre_id: str | None) -> str | None:
    if centre_id is None:
        return None
    value = db.exec(select(Centre.name).where(Centre.id == centre_id)).first()
    return str(value) if value else UNAVAILABLE


def centre_scope(db: Session, centre_ids: set[str] | None) -> str | list[str]:
    if centre_ids is None:
        return "All centres"
    if not centre_ids:
        return []
    rows = db.exec(select(Centre.id, Centre.name).where(Centre.id.in_(centre_ids))).all()
    names = {row[0]: row[1] for row in rows}
    return sorted(str(names.get(centre_id) or UNAVAILABLE) for centre_id in centre_ids)
```

Implement the other resolvers with these exact public values:

- event: `Event.name`;
- seva area: ancestor names joined with ` / `;
- certificate: `CertificateType.name`;
- waitlist type: configured name field;
- user: trimmed `first_name + last_name`, then `username`;
- Sevadar: current human reference, then `#<simsv1_sevadar_id>`, then `Unavailable`.

`public_export_headers` must omit `X-Generation-Id`. It must return `X-Filter-Scope` only from the already-resolved public scope:

```python
def public_export_headers(result: object, *, include_filter_scope: bool = True) -> dict[str, str]:
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Checksum-SHA256": result.checksum_sha256,
        "X-Generated-At": result.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "X-Classification": result.classification,
        "X-Stream-Expires-At": result.stream_expires_at.astimezone(UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    }
    if include_filter_scope:
        headers["X-Filter-Scope"] = json.dumps(result.filter_scope, sort_keys=True)
    return headers
```

- [ ] **Step 4: Implement the test-only download assertion**

`assert_no_uuid_in_download` must inspect all response headers and the body. For ZIP/XLSX, inspect archive member names and decoded XML/JSON/CSV/text members. If a member is another XLSX, inspect its ZIP members too.

```python
UUID_RE = re.compile(
    rb"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)


def assert_no_uuid_in_download(response) -> None:
    header_bytes = "\n".join(f"{key}:{value}" for key, value in response.headers.items()).encode()
    assert UUID_RE.search(header_bytes) is None
    _assert_payload_has_no_uuid(response.content, response.headers.get("content-type", ""))
```

Do not treat hexadecimal checksums or selection counts as UUIDs. The regex must require the canonical hyphenated UUID shape.

- [ ] **Step 5: Run focused tests**

Run:

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_export_presentation.py -q
uv run --locked ruff check app/services/export_presentation.py app/tests/export_assertions.py app/tests/test_export_presentation.py
uv run --locked ruff format --check app/services/export_presentation.py app/tests/export_assertions.py app/tests/test_export_presentation.py
```

Expected: all pass.

- [ ] **Step 6: Commit the shared contract**

```bash
git add apps/backend/app/services/export_presentation.py apps/backend/app/tests/export_assertions.py apps/backend/app/tests/test_export_presentation.py
git commit -m "fix: define public export identifiers"
```

---

### Task 2: Fix directory, waitlist and assignment CSV exports

**Files:**
- Modify: `apps/backend/app/services/sangat_list_export.py`
- Modify: `apps/backend/app/services/family_list_export.py`
- Modify: `apps/backend/app/services/sevadar_list_export.py`
- Modify: `apps/backend/app/services/waitlist_list_export.py`
- Modify: `apps/backend/app/services/seva_assignment_list_export.py`
- Modify: `apps/backend/app/api/routes/sangat.py`
- Modify: `apps/backend/app/api/routes/sevadars.py`
- Modify: `apps/backend/app/api/routes/waitlist.py`
- Modify: `apps/backend/app/api/routes/seva.py`
- Modify: `apps/backend/app/api/routes/bulk_operations.py`
- Test: `apps/backend/app/tests/test_sangat_list_export.py`
- Test: `apps/backend/app/tests/test_family_list_export.py`
- Test: `apps/backend/app/tests/test_sevadar_list_export.py`
- Test: `apps/backend/app/tests/test_waitlist_list_export.py`
- Test: `apps/backend/app/tests/test_seva_assignment_list_export.py`
- Test: `apps/backend/app/tests/test_bulk_operations.py`

**Interfaces:**
- Consumes Task 1 label resolvers, header builder and download assertion.
- Produces public filter scopes with no `_id` or `_ids` keys.

- [ ] **Step 1: Add failing endpoint assertions**

For every successful export response in the six test files, call:

```python
assert_no_uuid_in_download(response)
assert "Melbourne Regional Centre" in response.text
assert centre.id not in response.text
assert "x-generation-id" not in response.headers
```

Add exact filter-scope assertions. Example for Sangat:

```python
scope = json.loads(response.headers["X-Filter-Scope"])
assert scope["centres"] == ["Melbourne Regional Centre"]
assert scope["selected_centre"] == "Melbourne Regional Centre"
assert "allowed_centres" not in scope
assert "centre_id" not in scope
```

For Waitlist, seed a named waitlist type and assigned caller. Assert `waitlist_type` and `assigned_caller` contain names. Assert the CSV has no `Entry ID` column.

For Seva assignments, assert the CSV has no `Seva ID` column and still has `Sevadar ID`, category, area, sub-area and event names.

For bulk CSV exports, assert `X-Generation-Id` is absent while the selection revision hash and included/excluded counts remain unchanged.

- [ ] **Step 2: Run the focused tests and confirm UUID failures**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest \
  app/tests/test_sangat_list_export.py \
  app/tests/test_family_list_export.py \
  app/tests/test_sevadar_list_export.py \
  app/tests/test_waitlist_list_export.py \
  app/tests/test_seva_assignment_list_export.py \
  app/tests/test_bulk_operations.py -q
```

Expected: failures show UUIDs in filter scopes, generation headers and the two raw ID columns.

- [ ] **Step 3: Convert each filter scope at the service boundary**

Change each `freeze_filter_scope` to accept `db: Session`. Keep UUID parameters for querying, but return public keys and labels. Example:

```python
def freeze_filter_scope(
    db: Session,
    allowed_centres: set[str] | None,
    centre_id: str | None,
    search: str | None,
    limit: int,
) -> dict[str, Any]:
    return {
        "centres": centre_scope(db, allowed_centres),
        "selected_centre": centre_name(db, centre_id),
        "search": search,
        "limit": limit,
    }
```

Apply the same rule to denial and TOTP audit paths. Audit records may store this public scope; filtering still uses the original UUID arguments.

For Waitlist, resolve `waitlist_type_id` and `assigned_caller_id`. For Seva assignment and Sevadar list scopes, resolve seva-area and event filters to full labels.

- [ ] **Step 4: Remove non-public row identifiers**

Make these clean CSV cutovers:

- Waitlist: remove `Entry ID` and `WaitlistExportRow.entry_id`.
- Seva assignment: remove `Seva ID` and `SevaAssignmentExportRow.seva_id`.
- Keep Sangat, family and Sevadar IDs only through their existing human-reference resolvers.
- Replace every `centres.get(id, id)` fallback with `centres.get(id, "Unavailable")`.

- [ ] **Step 5: Remove public generation metadata**

Delete `# generation_id` rows from all five CSV renderers. Replace duplicated route header dictionaries with `public_export_headers(result)`. In `bulk_operations._export_headers`, remove `X-Generation-Id`; retain the selection revision hash, counts and normal cache headers.

Do not remove `generation_id` from service result objects or audit entity IDs.

- [ ] **Step 6: Run focused tests and static checks**

Run the command from Step 2, then:

```bash
uv run --locked ruff check app/services app/api/routes app/tests/test_sangat_list_export.py app/tests/test_family_list_export.py app/tests/test_sevadar_list_export.py app/tests/test_waitlist_list_export.py app/tests/test_seva_assignment_list_export.py app/tests/test_bulk_operations.py
uv run --locked ruff format --check app/services app/api/routes app/tests
```

Expected: all pass.

- [ ] **Step 7: Commit directory exports**

```bash
git add apps/backend/app/services/sangat_list_export.py apps/backend/app/services/family_list_export.py apps/backend/app/services/sevadar_list_export.py apps/backend/app/services/waitlist_list_export.py apps/backend/app/services/seva_assignment_list_export.py apps/backend/app/api/routes/sangat.py apps/backend/app/api/routes/sevadars.py apps/backend/app/api/routes/waitlist.py apps/backend/app/api/routes/seva.py apps/backend/app/api/routes/bulk_operations.py apps/backend/app/tests/test_sangat_list_export.py apps/backend/app/tests/test_family_list_export.py apps/backend/app/tests/test_sevadar_list_export.py apps/backend/app/tests/test_waitlist_list_export.py apps/backend/app/tests/test_seva_assignment_list_export.py apps/backend/app/tests/test_bulk_operations.py
git commit -m "fix: remove UUIDs from directory exports"
```

---

### Task 3: Fix attendance exports

**Files:**
- Modify: `apps/backend/app/services/attendance_register_export.py`
- Modify: `apps/backend/app/services/sevadar_attendance_report.py`
- Modify: `apps/backend/app/api/routes/attendance.py`
- Modify: `apps/backend/app/api/routes/reports_attendance.py`
- Modify: `apps/backend/app/api/routes/sangat_attendance.py`
- Test: `apps/backend/app/tests/test_attendance_register_export.py`
- Test: `apps/backend/app/tests/test_sevadar_attendance_report.py`
- Test: `apps/backend/app/tests/test_sangat_attendance.py`
- Test: `apps/backend/app/tests/test_attendance_queries.py`

**Interfaces:**
- Consumes Task 1 helpers.
- Preserves all date, category, attendance count and checksum behaviour.

- [ ] **Step 1: Add failing response assertions**

Cover all four endpoints:

- `/api/v1/attendance/dashboard/export`;
- `/api/v1/attendance/register/export`;
- `/api/v1/reports/attendance/export`;
- `/api/v1/sangat-attendance/export`.

Assert no UUID appears in headers or body. Assert full centre and seva-area names appear where relevant. Assert:

```python
assert "Attendance ID" not in csv_headers
assert "Centre ID" not in csv_headers
assert "Centre" in csv_headers
```

- [ ] **Step 2: Run and confirm failures**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_attendance_register_export.py app/tests/test_sevadar_attendance_report.py app/tests/test_sangat_attendance.py app/tests/test_attendance_queries.py -q
```

- [ ] **Step 3: Remove raw row IDs and resolve scopes**

In `attendance_register_export.py`:

- remove `Attendance ID` from `CSV_COLUMNS`;
- remove `attendance_id` from `AttendanceRegisterExportRow` and rendered rows;
- keep the internal SQL ID only for ordering;
- change public filters to `centres`, `selected_centre`, `seva_area` and `sevadar` using Task 1 resolvers;
- remove `# generation_id`.

In `sangat_attendance.py`, remove the `Centre ID` column and `rec.centre_id` cell. Keep the full centre-name column.

In `sevadar_attendance_report.py`, convert `centre_ids` and `seva_area_id` filter metadata to names. Keep row UUIDs inside the JSON report model only for navigation; never write them into CSV.

`attendance/dashboard/export` already writes names only. Do not refactor it; add the invariant test and replace any UUID fallback if the test exposes one.

- [ ] **Step 4: Use public headers**

Use `public_export_headers` in attendance register and report routes. Do not add filter metadata to the two direct CSV endpoints that currently have none.

- [ ] **Step 5: Run focused tests and checks**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_attendance_register_export.py app/tests/test_sevadar_attendance_report.py app/tests/test_sangat_attendance.py app/tests/test_attendance_queries.py -q
uv run --locked ruff check app/services/attendance_register_export.py app/services/sevadar_attendance_report.py app/api/routes/attendance.py app/api/routes/reports_attendance.py app/api/routes/sangat_attendance.py
```

- [ ] **Step 6: Commit attendance exports**

```bash
git add apps/backend/app/services/attendance_register_export.py apps/backend/app/services/sevadar_attendance_report.py apps/backend/app/api/routes/attendance.py apps/backend/app/api/routes/reports_attendance.py apps/backend/app/api/routes/sangat_attendance.py apps/backend/app/tests/test_attendance_register_export.py apps/backend/app/tests/test_sevadar_attendance_report.py apps/backend/app/tests/test_sangat_attendance.py apps/backend/app/tests/test_attendance_queries.py
git commit -m "fix: remove UUIDs from attendance exports"
```

---

### Task 4: Fix certificate, compliance and induction exports

**Files:**
- Modify: `apps/backend/app/services/certificate_report.py`
- Modify: `apps/backend/app/services/compliance_report.py`
- Modify: `apps/backend/app/services/induction_report.py`
- Modify: `apps/backend/app/api/routes/reports_certificate.py`
- Modify: `apps/backend/app/api/routes/reports_compliance.py`
- Modify: `apps/backend/app/api/routes/reports_induction.py`
- Test: `apps/backend/app/tests/test_certificate_report.py`
- Test: `apps/backend/app/tests/test_compliance_report.py`
- Test: `apps/backend/app/tests/test_induction_report.py`

**Interfaces:**
- Consumes centre, certificate-type and public-header helpers.
- Leaves internal JSON row IDs available for existing report-row navigation.

- [ ] **Step 1: Add failing export tests**

For each `/export` endpoint, seed a centre named `Melbourne Regional Centre` and a certificate named `Working With Children Check`. Assert:

```python
assert_no_uuid_in_download(response)
rows = list(csv.reader(io.StringIO(response.text)))
assert "Melbourne Regional Centre" in response.text
assert centre.id not in response.text
assert certificate_type.id not in response.text
```

For each `X-Filter-Scope`, assert `centres`, `selected_centre` and `certificate_type` names, with no `_id` keys.

- [ ] **Step 2: Run and confirm current centre UUID failures**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_induction_report.py -q
```

- [ ] **Step 3: Resolve centre values before CSV rendering**

Do not write `row.centre_id` in any CSV. Resolve one centre-name map per report build and pass it to the renderer, or add a non-persisted `centre_name` field to report rows. Prefer one bulk query, not one query per row.

Use title-case public headers. In compliance CSV, change:

```python
"sevadar_id", "sangat_id", "centre_id"
```

to:

```python
"Sevadar", "Sangat", "Centre"
```

Keep human Sevadar and Sangat references already produced by `display_reference`.

- [ ] **Step 4: Convert filter metadata and route headers**

Change each scope builder to accept `db`. Resolve effective centres, selected centre and certificate type. Remove `# generation_id` where present and use `public_export_headers` in all three routes.

- [ ] **Step 5: Run focused tests and checks**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_certificate_report.py app/tests/test_compliance_report.py app/tests/test_induction_report.py -q
uv run --locked ruff check app/services/certificate_report.py app/services/compliance_report.py app/services/induction_report.py app/api/routes/reports_certificate.py app/api/routes/reports_compliance.py app/api/routes/reports_induction.py
```

- [ ] **Step 6: Commit compliance exports**

```bash
git add apps/backend/app/services/certificate_report.py apps/backend/app/services/compliance_report.py apps/backend/app/services/induction_report.py apps/backend/app/api/routes/reports_certificate.py apps/backend/app/api/routes/reports_compliance.py apps/backend/app/api/routes/reports_induction.py apps/backend/app/tests/test_certificate_report.py apps/backend/app/tests/test_compliance_report.py apps/backend/app/tests/test_induction_report.py
git commit -m "fix: use names in compliance exports"
```

---

### Task 5: Fix allocation and seva report exports

**Files:**
- Modify: `apps/backend/app/services/allocation_report_export.py`
- Modify: `apps/backend/app/services/seva_report.py`
- Modify: `apps/backend/app/api/routes/reports_allocation.py`
- Modify: `apps/backend/app/api/routes/reports_seva.py`
- Test: `apps/backend/app/tests/test_allocation_report_export.py`
- Test: `apps/backend/app/tests/test_seva_report.py`

**Interfaces:**
- Consumes centre, event, seva-area and public-header helpers.
- Does not change the internal allocation or seva JSON models used by the UI.

- [ ] **Step 1: Add failing allocation and seva export assertions**

Assert that allocation CSV headers are exactly business labels and contain no `_id` fields:

```python
assert headers == [
    "Event",
    "Centre",
    "Category",
    "Area",
    "Sub-area",
    "Required",
    "Allocated",
    "Variance",
    "Status",
]
```

Assert the body contains full event, centre and seva hierarchy names, and none of their UUIDs. Apply `assert_no_uuid_in_download` to both endpoints.

- [ ] **Step 2: Run and confirm allocation row and scope failures**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_allocation_report_export.py app/tests/test_seva_report.py -q
```

- [ ] **Step 3: Remove allocation UUID columns**

In `allocation_report_export.py`, remove public columns and cells for `event_id`, `centre_id`, `seva_area_id` and `sub_area_id`. Add or resolve `centre_name` once per row. Keep the internal IDs in `AllocationReportRow` because the JSON report and query logic use them.

Convert the public filter scope to:

```python
{
    "centres": centre_scope(db, allowed_centres),
    "event": event_name(db, event_id),
    "category": seva_area_path(db, category_id),
    "area": seva_area_path(db, area_id),
    "sub_area": seva_area_path(db, sub_area_id),
    "limit": limit,
}
```

- [ ] **Step 4: Convert seva report metadata**

Keep the existing business-data CSV rows. Replace `centre_ids`, `centre_id`, `category_id`, `area_id`, `sub_area_id` and `event_id` in the public filter scope with full labels. Remove `# generation_id` and use `public_export_headers` in both routes.

- [ ] **Step 5: Run focused tests and checks**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_allocation_report_export.py app/tests/test_seva_report.py -q
uv run --locked ruff check app/services/allocation_report_export.py app/services/seva_report.py app/api/routes/reports_allocation.py app/api/routes/reports_seva.py
```

- [ ] **Step 6: Commit allocation and seva reports**

```bash
git add apps/backend/app/services/allocation_report_export.py apps/backend/app/services/seva_report.py apps/backend/app/api/routes/reports_allocation.py apps/backend/app/api/routes/reports_seva.py apps/backend/app/tests/test_allocation_report_export.py apps/backend/app/tests/test_seva_report.py
git commit -m "fix: use business labels in report exports"
```

---

### Task 6: Fix ID-card and Sevadar profile downloads

**Files:**
- Modify: `apps/backend/app/services/id_card_list_export.py`
- Modify: `apps/backend/app/services/bulk_operations.py`
- Modify: `apps/backend/app/services/sevadar_profile_export.py`
- Modify: `apps/backend/app/api/routes/id_cards.py`
- Modify: `apps/backend/app/api/routes/bulk_operations.py`
- Modify: `apps/backend/app/api/routes/sevadars.py`
- Modify: `apps/frontend/src/lib/id-cards-api.ts`
- Test: `apps/backend/app/tests/test_id_card_list_export.py`
- Test: `apps/backend/app/tests/test_id_card_paper_print.py`
- Test: `apps/backend/app/tests/test_bulk_operations.py`
- Test: `apps/backend/app/tests/test_sevadar_profile_export.py`

**Interfaces:**
- Consumes public filter/header helpers and archive assertion.
- Keeps internal batch UUIDs in database records and JSON batch-list responses required for regeneration.

- [ ] **Step 1: Add failing tests for all card/profile downloads**

Apply `assert_no_uuid_in_download` to:

- ID-card CSV;
- paper-print PDF;
- Badgy ZIP;
- single Sevadar profile PDF;
- bulk profile ZIP.

Assert paper and Badgy responses contain `X-Id-Card-Batch-Number` but not `X-Id-Card-Batch-Id`. Assert profile responses do not contain `X-Generation-Id`.

Open the bulk profile ZIP and assert:

```python
manifest = json.loads(archive.read("manifest.json"))
assert "selection_input_revision" in manifest
assert all(UUID_RE.search(name.encode()) is None for name in archive.namelist())
assert all(UUID_RE.search(json.dumps(item).encode()) is None for item in manifest.get("excluded", []))
```

- [ ] **Step 2: Run and confirm header, manifest and filename failures**

```bash
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_id_card_list_export.py app/tests/test_id_card_paper_print.py app/tests/test_bulk_operations.py app/tests/test_sevadar_profile_export.py -q
```

- [ ] **Step 3: Make ID-card CSV identifiers public**

Change the CSV contract to:

- remove the internal `Card ID` column;
- keep `Card Code` as the card identifier;
- rename `Replaces Card ID` and `Replaced By Card ID` to `Replaces Card Code` and `Replaced By Card Code`;
- join the related card rows once and export their `card_code` values;
- never output `Internal reference` as an identifier;
- resolve filter centre and Sevadar values through Task 1.

Remove `# generation_id` and use public headers.

- [ ] **Step 4: Remove batch UUIDs from print responses**

Delete `X-Id-Card-Batch-Id` from paper and Badgy response headers and OpenAPI response documentation. Keep `X-Id-Card-Batch-Number`.

Update `id-cards-api.ts` so `downloadPaperPrintPdf` and `downloadBadgyPackage` no longer return `batchId`. Existing regeneration must continue to use the internal `batch.id` from the authenticated batch-list API, not a download header.

Update backend tests that currently load a batch by the header. Query it by the returned batch number:

```python
batch_number = response.headers["x-id-card-batch-number"]
batch = session.exec(select(IdCardBatch).where(IdCardBatch.batch_number == batch_number)).one()
```

- [ ] **Step 5: Remove profile archive UUIDs**

Change `archive_entry_name` to accept a public profile filename only. Do not append `record_id`.

```python
def archive_entry_name(profile_name: str) -> str:
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", profile_name)
    return safe_name if safe_name.endswith(".pdf") else f"{safe_name or 'profile'}.pdf"
```

Before writing the ZIP, reject duplicate member names with a clear `422` error. Profile filenames already contain the human Sevadar reference. If that reference resolves to `Unavailable`, add a bounded numeric sequence such as `profile-001.pdf`; do not use a UUID.

In the public manifest, keep classification, generated time, selection revision hash, included filenames and exclusion counts. Remove record UUIDs. An excluded item may contain `reference` only when a human Sevadar reference was resolved.

For the single profile export, build the scope as `{"sevadar": "SVD-…"}` and remove public generation metadata.

- [ ] **Step 6: Run backend and frontend focused tests**

```bash
cd apps/backend
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_id_card_list_export.py app/tests/test_id_card_paper_print.py app/tests/test_bulk_operations.py app/tests/test_sevadar_profile_export.py -q
uv run --locked ruff check app/services/id_card_list_export.py app/services/bulk_operations.py app/services/sevadar_profile_export.py app/api/routes/id_cards.py app/api/routes/bulk_operations.py app/api/routes/sevadars.py

cd ../frontend
npm run typecheck
npm run lint
```

- [ ] **Step 7: Commit card and profile downloads**

```bash
git add apps/backend/app/services/id_card_list_export.py apps/backend/app/services/bulk_operations.py apps/backend/app/services/sevadar_profile_export.py apps/backend/app/api/routes/id_cards.py apps/backend/app/api/routes/bulk_operations.py apps/backend/app/api/routes/sevadars.py apps/backend/app/tests/test_id_card_list_export.py apps/backend/app/tests/test_id_card_paper_print.py apps/backend/app/tests/test_bulk_operations.py apps/backend/app/tests/test_sevadar_profile_export.py apps/frontend/src/lib/id-cards-api.ts
git commit -m "fix: remove UUIDs from card and profile downloads"
```

---

### Task 7: Fix audit and rotation presentation

**Files:**
- Modify: `apps/backend/app/services/audit_explorer.py`
- Modify: `apps/backend/app/api/routes/audit.py`
- Modify: `apps/backend/app/api/routes/rotation.py`
- Modify: `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`
- Modify: `apps/frontend/src/lib/audit-display.ts`
- Test: `apps/backend/app/tests/test_audit_explorer.py`
- Test: `apps/backend/app/tests/test_route_authz.py`
- Create: `apps/backend/app/tests/test_rotation_exports.py`
- Test: `apps/frontend/src/lib/audit-display.test.ts`

**Interfaces:**
- Consumes download assertion and full-name centre resolver.
- Rotation workbook import continues to match current human Sevadar references and SIMS v1 IDs.

- [ ] **Step 1: Add failing audit export assertions**

Test CSV and JSON audit exports. Assert centre values are full names, not centre codes. Assert UUID-shaped correlation IDs, entity IDs and centre IDs become `Reference unavailable` or an existing human reference. Assert public headers and manifest contain no UUID generation ID.

- [ ] **Step 2: Add rotation download tests**

Create one cycle with UUID-backed proposals and a human Sevadar reference. Download the feedback XLSX, final XLSX and final ZIP. Apply `assert_no_uuid_in_download` to all three and assert the workbook contains the human Sevadar reference and full area names.

- [ ] **Step 3: Run and confirm failures**

```bash
cd apps/backend
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_audit_explorer.py app/tests/test_route_authz.py app/tests/test_rotation_exports.py -q
```

- [ ] **Step 4: Use full centre names in audit exports**

In `audit_explorer.py`, change centre lookups from `Centre.code` to `Centre.name` in:

- entity references for centre rows;
- filter-scope centre references;
- per-row centre references.

Remove public `generation_id` from CSV metadata, JSON manifest and response headers. Keep the internal value for audit persistence. Retain the existing redaction of UUIDs inside old/new audit values.

- [ ] **Step 5: Remove visible UUID fallbacks**

In `rotation/[cycleId]/page.tsx`, replace:

```tsx
p.current_area?.sub_area ?? p.current_area?.area ?? id
```

with:

```tsx
p.current_area?.sub_area ?? p.current_area?.area ?? "Unknown seva area"
```

In `audit-display.ts`, make `displayCorrelation` return `Reference unavailable` for a canonical UUID. This is defence in depth if an old audit row bypasses backend redaction.

Do not remove internal IDs used as React keys, links, request parameters or mutation values.

- [ ] **Step 6: Verify rotation workbook output**

Do not change workbook builders if the new tests pass. If a builder writes an internal ID, replace only that cell with the available human reference or full name. Do not add hidden identifier sheets.

- [ ] **Step 7: Run focused backend and frontend tests**

```bash
cd apps/backend
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_audit_explorer.py app/tests/test_route_authz.py app/tests/test_rotation_exports.py -q

cd ../frontend
npx vitest run --config vitest.config.ts src/lib/audit-display.test.ts
npm run typecheck
npm run lint
```

- [ ] **Step 8: Commit audit and rotation presentation**

```bash
git add apps/backend/app/services/audit_explorer.py apps/backend/app/api/routes/audit.py apps/backend/app/api/routes/rotation.py apps/backend/app/tests/test_audit_explorer.py apps/backend/app/tests/test_route_authz.py apps/backend/app/tests/test_rotation_exports.py apps/frontend/src/app/'(app)'/rotation/'[cycleId]'/page.tsx apps/frontend/src/lib/audit-display.ts apps/frontend/src/lib/audit-display.test.ts
git commit -m "fix: use public references in audit exports"
```

---

### Task 8: Add the complete endpoint regression matrix

**Files:**
- Create: `apps/backend/app/tests/test_public_export_identifier_contract.py`
- Modify only when an endpoint lacks reusable setup: the existing test file named in Tasks 2–7.

**Interfaces:**
- Consumes `assert_no_uuid_in_download`.
- Produces one parameterized inventory that prevents an endpoint from being omitted later.

- [ ] **Step 1: Define the canonical endpoint inventory**

Add this exact inventory to the test module:

```python
DOWNLOAD_ENDPOINTS = {
    "attendance_dashboard",
    "attendance_register",
    "audit_csv",
    "audit_json",
    "family_list",
    "id_card_list",
    "id_card_paper",
    "id_card_badgy",
    "allocation_report",
    "attendance_report",
    "certificate_report",
    "compliance_report",
    "induction_report",
    "seva_report",
    "rotation_feedback",
    "rotation_final",
    "rotation_final_zip",
    "sangat_attendance",
    "sangat_bulk",
    "sangat_list",
    "seva_assignment",
    "sevadar_bulk",
    "sevadar_profile_bulk",
    "sevadar_list",
    "sevadar_profile",
    "waitlist",
}
```

Each case must use the real FastAPI route and a UUID-backed database fixture. Do not test renderer source text.

- [ ] **Step 2: Assert public output and expected labels**

For every case:

```python
response = case.request(authz_client)
assert response.status_code == 200, response.text
assert_no_uuid_in_download(response)
for label in case.expected_labels:
    assert label.encode() in case.inspectable_payload(response)
```

The inspectable payload helper must decompress ZIP/XLSX members. For PDF, check headers, filename and the deterministic public text already covered by profile/card renderer tests.

- [ ] **Step 3: Add a coverage guard**

Compare the inventory with the expected operation IDs or route paths so a new report/export endpoint cannot appear without a contract case. Exclude uploads and non-download JSON list endpoints explicitly. The expected route set is the endpoint list in the spec.

- [ ] **Step 4: Run the contract test**

```bash
cd apps/backend
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_public_export_identifier_contract.py -q
```

Expected: all 26 named cases pass.

- [ ] **Step 5: Commit the regression matrix**

```bash
git add apps/backend/app/tests/test_public_export_identifier_contract.py
git commit -m "test: enforce public export identifiers"
```

---

### Task 9: Regenerate contracts and run final verification

**Files:**
- Modify if generated output changes: `packages/api-contracts/openapi.json`
- Modify if generated output changes: `packages/api-contracts/openapi-types.ts`
- Review: all files changed by Tasks 1–8

**Interfaces:**
- No new runtime interface.
- Confirms the complete SQLite release contract.

- [ ] **Step 1: Regenerate API artefacts**

```bash
# Run from the repository root.
uv run --project apps/backend --locked python scripts/verify_api_contract.py --write

cd apps/frontend
npm run contract:generate
npm run contract:check
```

- [ ] **Step 2: Run all backend gates**

```bash
cd apps/backend
uv run --locked --env-file .env.test python -m app.cli verify-test-database
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy app
uv run --locked python -m compileall -q app
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing
```

Expected: zero failures and zero skipped tests when run under the CI skip policy.

- [ ] **Step 3: Run all frontend gates**

Use the repository-required Node 24.18.0 and npm 12.0.1, then run:

```bash
cd apps/frontend
npm run contract:check
npm run lint
npm run typecheck
npm test
npm run format
npm run build
```

- [ ] **Step 4: Run repository checks**

```bash
cd ../..
uv run --project apps/backend --locked python scripts/validate_docs.py docs
uv run --project apps/backend --locked python scripts/validate_schema_refs.py
git diff --check
```

- [ ] **Step 5: Run an actual-download smoke test**

Start the isolated Docker Compose app on free ports. Sign in as an authorised user. Download at least:

- Sangat CSV;
- allocation CSV;
- compliance CSV;
- ID-card CSV;
- rotation XLSX;
- bulk profile ZIP.

Open each file, not only the download dialog. Confirm full centre names and human references are readable. Search the extracted files and response headers for this UUID pattern:

```text
[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}
```

Expected: no matches. Confirm that no visible fallback shows a centre code, state code or raw ID.

- [ ] **Step 6: Request independent review**

Ask a read-only reviewer to inspect the full diff against the spec. The reviewer must check:

- every endpoint in the inventory;
- UUIDs in body, headers, filenames and nested archives;
- full centre names rather than codes;
- internal audit persistence still retains traceability;
- no permission, TOTP, checksum or row-limit regression;

Fix every material finding, rerun focused checks, then rerun the full relevant gate.

- [ ] **Step 7: Commit generated artefacts and final fixes**

```bash
# Add only generated files that changed. Stage reviewer fixes by exact hunk.
git add packages/api-contracts/openapi.json packages/api-contracts/openapi-types.ts
git diff --cached --check
git commit -m "chore: refresh API contracts"
```

Do not push until `origin/main` has been merged and the repository pre-push CI sequence has passed.