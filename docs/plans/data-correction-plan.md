# Data correction and attendance timezone fix — implementation plan

**Goal:** Fix the attendance timezone recording logic to default to the deployment
centre instead of the sevadar's home centre, correct any mis-recorded attendance
rows, create families for orphan sangat records, and backfill suburb data from
`sangat_address` to `family`.

**Status:** Draft — pending user approval.

**Related plan:** `suburb-management-plan.md` consumes the completeness benefits
of this plan but is not blocked by it. The suburb schema, CRUD endpoints,
validation and UI enforcement can be implemented and validated independently;
this plan can land before or after suburb management.

---

## 1. Problem statement

### 1.1 Attendance timezone bug (code defect — forward-looking)

The function `_resolve_ops_centre_id()` in `app/api/routes/attendance.py` (line 82)
resolves the operations centre as:

```python
ops = requested or home
```

When `centre_id` is omitted from `AttendanceCreate`, the code falls back to the
sevadar's home centre via `sevadar_home_centre_id()`. This means a sevadar
registered at Adelaide who checks in at the Melbourne app instance gets:

- `centre_id` on the attendance row = Adelaide (incorrect)
- Timezone for UTC conversion = `Australia/Adelaide` (30 minutes off from Melbourne)
- `business_day` = derived from Adelaide local time (incorrect)

**Root cause:** The fallback should use the deployment centre (`DatabaseCentre`
singleton), not the sevadar's home centre. Each app instance is deployed per-centre.
Every check-in through a given instance is physically happening at that centre,
regardless of the sevadar's home registration.

**Affected code paths (all omit `centre_id` from the request body):**

| Path | Frontend source | What it sends |
|------|----------------|---------------|
| Check-in button (`CheckInButton`) | `sevadars/[id]/page.tsx` line 148 | `checkIn.mutate({})` — empty body |
| Manual attendance form | `components/attendance/manual-attendance.tsx` line 153 | `{ start_time, end_time }` only |
| Check-out button | `sevadars/[id]/page.tsx` line 142 | `checkout.mutate(undefined)` |

**Unaffected code path:**

| Path | Why safe |
|------|---------|
| QR check-in/check-out | `qr_credentials.py` line 599: `AttendanceCreate(centre_id=body.centre_id)` — always passes `body.centre_id` from the QR resolution request |

### 1.2 Deployment model constraint

Every app deployment is per-centre with its own isolated database. Melbourne's
database only holds Melbourne's data. If a sevadar from Adelaide visits Melbourne,
they check in through Melbourne's app — the attendance lands in Melbourne's
database. Cross-centre attendance records in a single database are always data
entry errors, never legitimate.

**Consequence:** Any attendance row where `centre_id != deployment_centre` is
definitively incorrect. No manual review needed — the deployment model itself
is the discriminator.

### 1.3 Migrated data status (verified)

The backup database at `legacy_data/migrated_files/20260915/database.sqlite`
(migration head `0127_restricted_auth_sessions`) contains:

| Metric | Value |
|--------|-------|
| Total attendance rows | 136,765 |
| Source = LEGACY | 136,765 (100%) |
| Source = MANUAL / QR / IMPORT | 0 |
| Distinct `centre_id` values | 1 (`fcff316e…` = Melbourne) |
| `database_centre` table | Does not exist (added in migration `0130`) |

All legacy rows already point to Melbourne and were converted using Melbourne's
timezone. No legacy data correction is needed in this database.

**Post-go-live impact:** Once a centre goes live and sevadars begin checking in
via the manual or check-in button paths, any sevadar whose home centre differs
from the deployment centre will produce incorrect attendance records. The count
depends on how many out-of-town sevadars have checked in since go-live.

### 1.4 Orphan sangat records

The legacy migration creates sangat records from `sangat_person` and links them
to families via `family_sangat` only when they appeared in a `sangat_family` in
the legacy Django database. Sangat not in a legacy family become orphans.

Migration `0064_family_owned_address` was designed to create single-person
families for these orphans, but it runs during `alembic upgrade head` BEFORE
the legacy data is populated — making it a no-op for fresh migrations. The
`deleted_at` column it references was later dropped by migration `0118`.

**Verified count:** 4,783 orphan sangat records exist with no `family_sangat`
link.

### 1.5 Suburb data backfill

Suburb data currently lives in two places:

- `family` table — 323 records with suburb values (the active write path)
- `sangat_address` table — 4,966 records with suburb values (legacy, no active
  write paths)

For the orphan sangat who will gain families in this fix, their suburb data
needs to be copied from `sangat_address` to the new `family` record. For
existing families with no suburb but whose members have `sangat_address` data,
the suburb should also be backfilled.

---

## 2. Solution design

### 2.1 Code fix — `_resolve_ops_centre_id` default to deployment centre

Change the fallback order from `requested or home` to
`requested or deployment or home`.

**Before:**

```python
def _resolve_ops_centre_id(db, sevadar_id: str, requested: str | None) -> str:
    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    ops = requested or home
    assert_sevadar_may_operate_at(db, sevadar_id=sevadar_id, centre_id=ops)
    return ops
```

**After:**

```python
def _resolve_ops_centre_id(db, sevadar_id: str, requested: str | None) -> str:
    home = sevadar_home_centre_id(db, sevadar_id)
    if home is None:
        raise HTTPException(status_code=404, detail="Sevadar not found")
    deployment = db.execute(
        text("SELECT centre_id FROM database_centre WHERE singleton = 1")
    ).scalar()
    ops = requested or deployment or home
    assert_sevadar_may_operate_at(db, sevadar_id=sevadar_id, centre_id=ops)
    return ops
```

**Rationale for the three-tier fallback:**

1. `requested` — explicit centre_id from the caller (e.g., QR check-in). Highest priority.
2. `deployment` — the physical centre where this app instance runs. Correct default.
3. `home` — last resort if `database_centre` is somehow empty (defensive; should not happen in production).

**Interaction with `assert_sevadar_may_operate_at`:** The assertion at line 83
checks whether the sevadar has a home or active operational placement at the
resolved centre. With the deployment centre as default:

- Home sevadars (home == deployment): passes trivially (`home == centre_id`).
- Visiting sevadars with an active placement at the deployment centre: passes
  via `has_active_placement()`, and the correct timezone is applied.
- Visiting sevadars WITHOUT a placement: assertion fails with 422 — which is
  correct. A sevadar should not check in at a centre where they are not placed.

The current bug (defaulting to home) masks this problem: the assertion passes
trivially because `home == home`, the wrong centre_id is stored, and the wrong
timezone is applied. The fix tightens both the timezone logic and the access
control in one change.

### 2.2 Attendance correction — CLI command (not a migration)

The attendance timezone correction is implemented as a **rerunnable CLI command**
rather than an Alembic migration. This avoids the Alembic stamping problem: if
a migration runs before `database_centre` is populated and skips gracefully,
Alembic still stamps it as applied — a subsequent re-run after the singleton is
seeded would not re-execute. A CLI command can be invoked at any time, as many
times as needed, and reports what it did.

**Command:** `simsctl correct-attendance` (or `python -m app.cli correct-attendance`)

Corrects attendance rows where `centre_id != deployment_centre`.

**Algorithm:**

```
For each row in sevadar_attendance
  WHERE centre_id != (SELECT centre_id FROM database_centre WHERE singleton = 1):

  1. wrong_tz = centre_timezone(wrong_centre_id)   -- e.g., Australia/Adelaide
  2. right_tz = centre_timezone(deployment_centre)  -- e.g., Australia/Melbourne
  3. For each timestamp column (event_time, event_end_time, start_time, end_time,
     scheduled_time):
     a. Recover original local wall-clock time:
        local = stored_utc.replace(tzinfo=UTC).astimezone(wrong_tz).replace(tzinfo=None)
     b. Re-convert to UTC using the correct timezone:
        correct_utc = local.replace(tzinfo=right_tz).astimezone(UTC)
     c. Update the column with correct_utc
  4. Recompute business_day from the corrected event_time in the deployment
     centre's timezone
  5. Set centre_id = deployment_centre
  6. Append to manual_reason: "timezone corrected from {wrong} to {right}"
```

**Reverse-conversion approach:** This is self-contained — no dependency on the
original legacy database. The stored naive-UTC value is reverse-converted through
the wrong timezone to recover the original local wall-clock time, then
re-converted through the correct timezone. The math is exact for unambiguous
timestamps. For DST-ambiguous times (the ~1 hour overlap during autumn clock
change), the fold is preserved from the original conversion.

**Idempotency:** The WHERE clause (`centre_id != deployment_centre`) is the
idempotency check. Once a row is corrected, its `centre_id` equals the
deployment centre and it will not be selected again.

### 2.3 Orphan sangat family creation

Reproduce the logic from migration `0064_family_owned_address` with corrections
for the current schema (no `deleted_at` column):

```sql
SELECT m.id, m.centre_id, m.created_by
FROM sangat m
WHERE NOT EXISTS (
  SELECT 1 FROM family_sangat fm WHERE fm.sangat_id = m.id
)
ORDER BY m.id
```

For each orphan:
1. Create a new `family` record with `centre_id` from the sangat
2. Create a `family_sangat` link
3. Allocate a human reference for the new family
4. Backfill suburb/state/postcode from `sangat_address` (if available)

### 2.4 Suburb backfill for existing families

For families that already exist but have no suburb data, backfill from
`sangat_address` using the best available address record:

```sql
UPDATE family
SET suburb = (
  SELECT TRIM(candidate.suburb)
  FROM family_sangat link
  JOIN sangat_address candidate ON candidate.sangat_id = link.sangat_id
  WHERE link.family_id = family.id AND candidate.is_primary = 1
    AND TRIM(COALESCE(candidate.suburb, '')) != ''
  ORDER BY candidate.created_at, candidate.id
  LIMIT 1
)
WHERE TRIM(COALESCE(suburb, '')) = ''
```

Same pattern for `state` and `postcode`.

---

## 3. Commit plan

Feature branch `feat/data-corrections`. Atomic commits, Conventional Commits format.

### Commit 1 — `fix: default attendance centre to deployment centre`

**Files:**
- `apps/backend/app/api/routes/attendance.py` — edit `_resolve_ops_centre_id()`

Changes:
- Query `database_centre` for the deployment centre
- Fallback order: `requested or deployment or home`
- Add import for `text` from sqlalchemy (already imported)

**Test coverage:**
- `apps/backend/app/tests/test_attendance.py` — add test case: sevadar with
  home centre A checking in at deployment centre B gets `centre_id = B` on
  the attendance record

### Commit 2 — `fix: orphan family creation and suburb backfill migration`

**Alembic migration `0133_data_corrections`**

This migration handles orphan family creation and suburb backfill only. These
operations do NOT depend on `database_centre` — they use `sangat.centre_id`
and `sangat_address` data, both of which exist from the legacy migration.

**Migration logic (in order):**

1. **Create families for orphan sangat:** Find all sangat with no
   `family_sangat` link, create single-person families, link them, and allocate
   human references.

2. **Backfill suburb data:** For families with no suburb, copy suburb/state/postcode
   from the best available `sangat_address` record.

**Files:**
- `apps/backend/app/alembic/versions/0133_data_corrections.py` — new

**Idempotency:**
- Orphan family: `WHERE NOT EXISTS (SELECT 1 FROM family_sangat ...)` — linked
  sangat are not re-processed
- Suburb backfill: `WHERE TRIM(COALESCE(suburb, '')) = ''` — populated families
  are not overwritten

### Commit 3 — `fix: attendance timezone correction CLI command`

**CLI command** following the `backfill-identifiers` pattern (rerunnable, not a
one-shot migration). This avoids the Alembic stamping flaw: a migration that
skips gracefully when `database_centre` is not yet populated still gets stamped
as applied, preventing re-execution after the singleton is seeded.

**Command:** `simsctl correct-attendance`

**Prerequisite:** `database_centre` table must exist and be populated (migration
`0130` + production seeding). The command checks for this and exits with a clear
message if not present.

**Logic:**

1. **Guard check:** Verify `database_centre` has exactly one row. If not, print
   an error message and exit without changes.

2. **Fix attendance centre_id and timestamps:** For every `sevadar_attendance`
   row where `centre_id != deployment_centre`:
   - Reverse-convert stored UTC timestamps through the wrong centre's timezone
     to recover the original local wall-clock time
   - Re-convert to UTC using the deployment centre's timezone
   - Recompute `business_day`
   - Set `centre_id = deployment_centre`
   - Append correction note to `manual_reason`

3. **Report:** Print the number of rows corrected (or "0 rows needed correction"
   if none found).

**Files:**
- `apps/backend/app/cli/correct_attendance.py` — new
- `apps/backend/app/cli/__init__.py` — register the new command

**Idempotency:**
- `WHERE centre_id != deployment_centre` — corrected rows are not re-selected.
  Running the command a second time finds zero rows and reports accordingly.

### Commit 4 — `test: data correction and attendance CLI coverage`

**Files:**
- `apps/backend/app/tests/test_data_corrections.py` — new

**Test cases:**
- `test_orphan_sangat_gets_family` — sangat without family_sangat link gets a
  new single-person family
- `test_existing_family_link_not_duplicated` — sangat already in a family is
  skipped
- `test_suburb_backfilled_from_sangat_address` — family with no suburb gets
  suburb from linked sangat_address
- `test_suburb_not_overwritten` — family with existing suburb is not changed
- `test_attendance_centre_corrected` — row with wrong centre_id gets corrected
  to deployment centre, timestamps re-converted, business_day recomputed
- `test_attendance_already_correct_skipped` — row with correct centre_id is
  untouched
- `test_cli_exits_without_database_centre` — clear error message when singleton
  is missing
- `test_cli_reports_zero_when_nothing_to_fix` — command runs cleanly when all
  rows already correct
- `test_timestamp_reverse_conversion_accuracy` — verify the reverse-conversion
  math: store a known local time as UTC via wrong timezone, run the correction,
  compare result against the correct UTC value

---

## 4. Migration numbering

This plan's migration uses `0133`. The suburb management plan
(`suburb-management-plan.md`) uses `0132` and can land first — the two plans
are independent.

Current Alembic head: `0131_canonical_centre_codes`.

---

## 5. Risk assessment

| Risk | Mitigation |
|------|-----------|
| Reverse timezone conversion loses precision during DST transitions | The conversion is exact for unambiguous timestamps. For the ~1-hour autumn DST overlap, both fold=0 and fold=1 produce the same local wall-clock time — the reverse conversion recovers that same local time. Re-conversion to the correct timezone may hit the same ambiguity, but both candidate UTC instants are within 1 hour of each other and the business_day is the same. |
| `database_centre` not populated when CLI command runs | The attendance correction is a CLI command, not a migration, so it avoids the Alembic stamping flaw. If no `database_centre` row exists, the command prints an error and exits. The operator runs it again after the singleton is seeded. The orphan family migration (commit 2) does not depend on `database_centre` at all. |
| Orphan family creation assigns wrong centre | Each orphan sangat has a `centre_id` that was set during legacy migration. The new family inherits this value. In a per-centre deployment, all sangat should share the same centre_id. |
| Human reference allocation during migration | Uses the same `allocate_human_reference_for_request()` as migration 0064. Safe for batch use. |
| Concurrent app usage during migration | Alembic migrations run under an exclusive transaction. No concurrent writes during the migration window. |
| Large row count causes slow migration | 136,765 attendance rows is the upper bound for legacy data. The WHERE clause filters to only mis-matched rows, which should be a small subset (possibly zero for the Melbourne DB). Orphan sangat: 4,783 rows. Both are well within SQLite's single-transaction capacity. |

---

## 6. Acceptance criteria

1. After commit 1, a sevadar whose home centre differs from the deployment
   centre gets `centre_id = deployment_centre` on their attendance record when
   no explicit `centre_id` is passed.
2. After commit 1, QR check-in continues to use the explicitly provided
   `centre_id` (no regression).
3. After commit 2, every sangat record is linked to exactly one family via
   `family_sangat`.
4. After commit 2, families created for orphan sangat have suburb/state/postcode
   backfilled from `sangat_address` where available.
5. After commit 2, existing family suburb data is not overwritten.
6. After commit 3 (`simsctl correct-attendance`), all `sevadar_attendance` rows
   have `centre_id` equal to the deployment centre (or the command exits with a
   clear message if `database_centre` is not yet populated).
7. After commit 3, all timestamps on corrected rows are re-derived using the
   deployment centre's timezone, and `business_day` is recomputed.
8. The migration (commit 2) is idempotent — running it twice produces the same
   result. The CLI command (commit 3) is rerunnable — subsequent runs find zero
   rows and report accordingly.
9. All tests pass, including new data-correction tests.

---

## 7. Relationship to suburb management plan

This plan is **related to** the suburb management plan
(`docs/plans/suburb-management-plan.md`) but neither plan blocks the other.

This plan improves data completeness by:

- Creating families for all orphan sangat (required for full suburb coverage)
- Backfilling suburb data from `sangat_address` to `family`

The suburb plan's code changes (CRUD endpoints, validation, UI enforcement)
work independently — they apply to new writes going forward. If this plan
lands after the suburb plan, orphan sangat simply will not have suburb data
until the correction runs; all new writes are validated correctly either way.

Migration numbering: this plan uses `0133`, the suburb plan uses `0132`. If
the suburb plan lands first, this plan chains from `0132`. If this plan lands
first, the suburb plan's migration number is adjusted accordingly.

---

## 8. Execution order for production

For a centre that has already gone live:

1. Deploy the code fix (commit 1) first — stops the bleeding
2. Run `alembic upgrade head` to execute the orphan family and suburb backfill
   migration (commit 2)
3. Ensure `database_centre` is populated with the correct centre_id
4. Run `simsctl correct-attendance` (commit 3) to fix any mis-recorded rows
5. Verify: `SELECT COUNT(*) FROM sevadar_attendance WHERE centre_id != (SELECT centre_id FROM database_centre WHERE singleton = 1)` returns 0
6. Verify: `SELECT COUNT(*) FROM sangat WHERE NOT EXISTS (SELECT 1 FROM family_sangat WHERE family_sangat.sangat_id = sangat.id)` returns 0

For a centre that has not yet gone live:

1. Deploy all commits together
2. Run `alembic upgrade head` — the orphan family migration creates families and
   backfills suburb data
3. Run `simsctl correct-attendance` — finds zero rows to correct (all legacy
   rows already have the correct centre_id) and reports accordingly
