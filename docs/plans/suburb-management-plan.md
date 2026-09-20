# Suburb management — implementation plan

**Goal:** Replace the current free-text suburb fields with enforced selection from a
canonical suburb/postcode table, auto-fill postcode on suburb selection, and provide
an admin settings page for managing the suburb list.

**Status:** Finalised — implementation scope and design decisions are locked; ready for implementation.

**Related plan:** `docs/plans/data-correction-plan.md` creates families for the
4,783 orphan sangat records and backfills suburb data from `sangat_address` to
`family`. That plan improves data completeness but is **not an implementation
prerequisite** for this plan — the suburb schema, CRUD endpoints, validation and
UI enforcement work independently. The data correction can land before or after
this plan. If it lands after, orphan sangat simply will not have suburb data
until the correction runs; all new writes are validated correctly either way.

The related draft currently labels itself a prerequisite. This plan resolves that
dependency question for implementation: data correction is a follow-up data
completeness operation, not a blocker for delivering or validating suburb
management.

---

## 1. Current state

The foundation is already in place.

| Layer | What exists | Reference |
|-------|------------|-----------|
| **Model** | `Suburb(AuditBase)` with `name`, `state`, `postcode` + UNIQUE on `(name, state)` | `app/models/suburb.py` |
| **Migration** | `0008_suburb` — creates the table and indexes | `alembic/versions/0008_suburb.py` |
| **API** | `GET /suburbs?state=` — read-only list, returns `[{name, postcode, state}]` | `app/api/routes/suburbs.py` |
| **Frontend hook** | `useSuburbs(state)` — fetches suburb list with aggressive caching | `lib/suburbs-api.ts` |
| **Frontend component** | `SuburbInput` — native `<datalist>`, allows free text | `components/suburb-input.tsx` |
| **Seeded data** | 3,004 suburbs from legacy `configmgmt_address` (2,884 VIC, 58 NSW, 48 SA, 5 ACT, 3 NT, 3 TAS, 2 QLD, 1 WA) | legacy migration `stages/reference.py` lines 298–347 |
| **Seed script** | `scripts/seed_suburbs.py` — standalone idempotent re-seed | standalone script |
| **Consumers** | `sangat/new`, `sangat/edit` (household + new family), `sevadars/new` | frontend forms |

**Data integrity check (verified against migrated DB):**

- 323 family records with suburb → 0 unmatched against canonical list
- 4,966 sangat_address records with suburb → 0 unmatched against canonical list
- Enforcing selection from the list will not break any existing records

---

## 2. What changes

### 2.1 Design decisions (confirmed with user)

| Decision | Choice |
|----------|--------|
| Postcode behaviour | Read-only, auto-populated from the suburb table on selection. Non-editable by the end user — no override option. Backend auto-sets `family.postcode` from `suburb.postcode` when the suburb is written. |
| Free text vs enforced | Enforce selection from canonical list (no free-typed suburbs) |
| Admin scope | Global — one settings page for all states, filtered by state dropdown |
| Suburb IDs | Internal only — admin settings page uses a separate `GET /suburbs/manage?state=` endpoint that includes opaque IDs (needed for PATCH/DELETE); form-facing `GET /suburbs?state=` continues returning `{name, postcode, state}` only, unchanged |

### 2.2 Scope boundary

In scope:
- CRUD endpoints for suburb management (admin settings only)
- `suburb.manage` permission + migration to seed it
- Settings page for suburb administration
- Upgrade `SuburbInput` from `<datalist>` to a searchable combobox that enforces selection
- Read-only postcode display on forms, auto-populated from the suburb table
- Backend auto-sets `family.postcode` from `suburb.postcode` when suburb is written
- Backend validation rejecting suburb values not in the canonical list on family write paths

Out of scope (no changes needed):
- The `suburb` table schema — it already has the right shape
- The `Suburb` model — already correct
- Legacy migration — already seeds suburb data correctly
- `sangat_address` table — suburb data on member forms maps to the family level, not sangat_address
- Waitlist — no suburb/address fields
- Existing suburb/postcode columns on `family` and `centre` — remain as free-text strings (the canonical list feeds the UI; the stored value is the suburb name string, not a FK)

---

## 3. Commit plan

Following REPO_GOVERNANCE.md: atomic commits, feature branch `feat/suburb-management`,
Conventional Commits format.

**UI implementation rule:** All frontend changes (commits 4 and 5) must use the
`/impeccable` skill to ensure alignment with the wider design guideline of the app
and consistency with the existing design theme. This applies to the new settings
page, the redesigned `SuburbInput` combobox, and any form layout adjustments in
consumer pages. The implementing agent must invoke `/impeccable` before writing
any UI code and follow its output for spacing, typography, colour, component
patterns and responsive behaviour.

### Commit 1 — `feat: add suburb.manage permission`

**Alembic migration `0132_suburb_manage_permission`**

Seeds the `suburb.manage` permission into the `permission` table and assigns it
to every role that currently has `document_type.manage` (the closest analogue —
both are reference-data admin permissions).

**Files:**
- `apps/backend/app/models/role_enum.py` — add the permission catalogue entry
  and grant it to the same role matrix entries that currently receive
  `document_type.manage`
- `apps/backend/app/alembic/versions/0132_suburb_manage_permission.py` — new

The runtime permission catalogue and role matrix must be updated together with
the migration. The migration remains data-safe for already-seeded databases:
look up the existing `document_type.manage` permission, insert `suburb.manage`,
then insert matching `role_permission` rows for the same roles without
duplicating existing rows.

### Commit 2 — `feat: suburb CRUD API endpoints`

Extend `app/api/routes/suburbs.py` with admin list, `POST`, `PATCH`, `DELETE`
endpoints. The existing `GET /suburbs` endpoint is untouched.

**Existing endpoint (no change):**
- `GET /suburbs?state=` — read, requires `sangat.read`. Returns
  `[{name, postcode, state}]` without IDs. Used by form comboboxes. No change.

**New endpoints:**

```
GET    /suburbs/manage   — admin list with IDs (requires suburb.manage)
POST   /suburbs          — create suburb (requires suburb.manage)
PATCH  /suburbs/{id}     — update suburb name/postcode (requires suburb.manage)
DELETE /suburbs/{id}     — remove suburb (requires suburb.manage)
```

**`GET /suburbs/manage?state=`** returns `[{id, name, postcode, state}]` — the
same data as `GET /suburbs` but with opaque IDs included. Used exclusively by
the settings page (commit 4) for targeting PATCH/DELETE. This avoids polluting
the form-facing endpoint with IDs that form consumers do not need.

**New Pydantic schemas (in the same file):**

```python
class SuburbCreate(SQLModel):
    name: str                      # required, max 100
    state: AustralianState         # required
    postcode: str | None = None    # optional, max 4

class SuburbUpdate(SQLModel):
    name: str | None = None
    postcode: str | None = None
```

**Business rules:**
- `POST`: reject if `(name, state)` already exists (409 Conflict)
- `PATCH`: reject if renaming would collide with an existing `(name, state)` pair
- `DELETE`: reject if any `family.suburb` references this suburb name + matching
  state (409 Conflict with actionable message). Only `family` is checked —
  `sangat_address` is legacy/read-only and not the operational authority for
  suburb data after the related data-correction plan completes.
- All three record audit entries via `audit_service.record_registered()`

**Files:**
- `apps/backend/app/api/routes/suburbs.py` — edit (add endpoints + schemas)

### Commit 3 — `feat: backend suburb validation and postcode auto-set`

Two responsibilities:

1. **Validate** — reject any suburb value not present in the `suburb` table for
   the relevant state (422 with actionable message).
2. **Auto-set postcode** — when a suburb is written to a family record, look up
   the matching `suburb.postcode` and persist it to `family.postcode`
   automatically. The frontend never sends a postcode value; the backend is the
   single source of truth for this derivation.

**Affected write paths (family-level only):**

Suburb data lives on the `family` table. There are no standalone family CRUD
routes (`POST /families`, `PATCH /families/{id}` do not exist). Family writes
flow through these routes:

- `POST /sangat` — creates a new sangat + family via `FamilyCreateInline`
  (in `app/api/routes/sangat.py`)
- `PATCH /sangat/{id}` — may update the linked family's suburb
- `POST /sangat/{id}/family` — creates or links a family to an existing sangat
  (calls `set_family_suburb_for_sangat()`)
- `POST /sevadars/register` — sevadar registration, creates family
  (in `app/api/routes/sevadars.py`)
- `PATCH /sevadars/{id}` — may update the linked family's suburb

**Not in scope:**
- `sangat_address` — separate table, not the family-level suburb. No validation
  change needed here.
- Waitlist — has no suburb/address fields.

**Implementation pattern:**

A shared service in `app/services/suburb_validation.py`:

```python
def validate_and_resolve_suburb(
    db: Session, suburb_name: str, state: str
) -> tuple[str, str | None]:
    """Validate suburb and return its canonical name and postcode.

    Raises 422 if the suburb is not recognised for the given state.
    """
    row = db.execute(
        text(
            "SELECT name, postcode FROM suburb "
            "WHERE LOWER(TRIM(name)) = LOWER(TRIM(:name)) AND state = :state"
        ),
        {"name": suburb_name, "state": state},
    ).first()
    if not row:
        raise HTTPException(
            status_code=422,
            detail=f"'{suburb_name}' is not a recognised suburb in {state}. "
                   "Select a suburb from the list, or ask an administrator to add it.",
        )
    return row.name, row.postcode
```

Called from each write path before persisting. The returned canonical name and
postcode are written to `family.suburb` and `family.postcode`; the caller never
needs to supply a postcode separately. When suburb is None/empty, validation is
skipped (suburb is optional on some forms).

State resolution is explicit at every write path: use the submitted family
state when present, otherwise resolve the centre's state before validation.
Never validate a suburb without a state. If the canonical postcode is null,
emit a structured warning so the data-quality gap is visible without rejecting
the otherwise valid suburb.

**Files:**
- `apps/backend/app/services/suburb_validation.py` — new
- `apps/backend/app/api/routes/sangat.py` — edit (add validation + auto-set postcode)
- `apps/backend/app/api/routes/sevadars.py` — edit (add validation + auto-set postcode)
- `apps/backend/app/services/family_household.py` — edit (`create_family()` and
  `set_family_suburb_for_sangat()` to call `validate_and_resolve_suburb()` and
  persist the returned canonical suburb name and postcode)

### Commit 4 — `feat: suburb settings page`

New settings page following the `document-types` pattern.

**Mandatory:** Use `/impeccable` skill before writing any UI code in this commit.
All layout, spacing, typography and component choices must align with the app's
existing design system.

**Frontend files:**
- `apps/frontend/src/app/(app)/settings/suburbs/page.tsx` — new
- `apps/frontend/src/app/(app)/settings/page.tsx` — edit (add card to CARDS array)
- `apps/frontend/src/lib/suburbs-api.ts` — edit (add mutation hooks)
- `apps/frontend/src/lib/query-keys.ts` — edit (add suburb mutation keys if needed)

**Settings page layout:**

```
Settings > Suburbs

[State filter: dropdown — All / VIC / NSW / SA / …]

┌─────────────────────────────────────────────────┐
│  Add suburb                                      │
│  [Name____] [Postcode____] [State: VIC ▼] [Add] │
└─────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────┐
│ Name             │ Postcode │ State │            │
│──────────────────│──────────│───────│────────────│
│ Albanvale        │ 3021     │ VIC   │ [Edit][✕]  │
│ Altona           │ 3018     │ VIC   │ [Edit][✕]  │
│ …                │          │       │            │
└──────────────────────────────────────────────────┘
```

Gated by `suburb.manage` permission. State filter defaults to the user's
current centre's state.

**New hooks in `suburbs-api.ts`:**

```typescript
export function useSuburbsManage(state)  // GET /api/v1/suburbs/manage?state= (includes IDs)
export function useCreateSuburb()        // POST /api/v1/suburbs
export function useUpdateSuburb()        // PATCH /api/v1/suburbs/{id}
export function useDeleteSuburb()        // DELETE /api/v1/suburbs/{id}
```

The settings page uses `useSuburbsManage(state)` (which includes IDs) instead
of the form-facing `useSuburbs(state)` (which omits IDs).

Each invalidates the `queryKeys.suburbs` cache on success.

**Settings hub card (in `settings/page.tsx`):**

```typescript
{
  href: "/settings/suburbs",
  icon: "list",
  title: "Suburbs",
  desc: "The canonical suburb and postcode list used across all member forms.",
  perm: "suburb.manage",
}
```

### Commit 5 — `feat: enforced suburb selection with read-only postcode display`

Replace the `SuburbInput` component from a `<datalist>` (allows free text) to a
searchable combobox that enforces selection from the canonical list, paired with
a read-only postcode display.

**Mandatory:** Use `/impeccable` skill before writing any UI code in this commit.
The combobox must match the app's existing input styling, dropdown patterns and
interaction conventions.

**Component redesign (`components/suburb-input.tsx`):**

The current component uses a native `<datalist>` which cannot enforce selection.
Replace with a controlled combobox pattern:
- Text input with type-ahead filtering
- Dropdown of matching suburbs from `useSuburbs(state)`
- Selection sets the suburb name via `onChange`
- Input rejects values not in the list (clears or shows validation message on blur)
- Keyboard navigation (arrow keys, Enter to select, Escape to close)
- A read-only postcode display is rendered alongside the suburb combobox,
  showing the postcode of the currently selected suburb. This is a display-only
  element — no `<input>` for postcode, no editable field, no override option.
  The postcode is derived client-side from the suburb list data for immediate
  visual feedback; the backend is the authoritative source and persists it
  independently (see commit 3).

**Important design note:** The current forms (`sangat/new`, `sangat/edit`,
`sevadars/new`) do NOT have a postcode input field. They only send the suburb
name. This commit adds a read-only postcode *display* next to the suburb
combobox — not an editable postcode input. The backend handles postcode
persistence from the suburb table (commit 3).

**Props:**

```typescript
interface SuburbInputProps {
  value: string;
  onChange: (suburb: string) => void;
  state: string | null | undefined;
  showPostcode?: boolean;  // NEW — render read-only postcode display (default true)
  style?: React.CSSProperties;
  placeholder?: string;
  required?: boolean;  // NEW — for form validation
}
```

Note: no `onPostcodeChange` callback. The postcode is not a form value the
consumer needs to capture — the backend derives and persists it. The component
displays it for user confirmation only.

**Consumer updates:**

The existing forms already send only the suburb name. The main change is
swapping `<datalist>` for the enforced combobox. No postcode wiring needed.

- `apps/frontend/src/app/(app)/sangat/new/page.tsx` — edit (swap SuburbInput)
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx` — edit (swap SuburbInput)
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx` — edit (swap SuburbInput)

**Files:**
- `apps/frontend/src/components/suburb-input.tsx` — rewrite
- `apps/frontend/src/app/(app)/sangat/new/page.tsx` — edit
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx` — edit
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx` — edit

### Commit 6 — `test: suburb management coverage`

**Backend tests:**

- `apps/backend/tests/test_suburb_api.py` — new
  - `test_list_suburbs_by_state` — existing behaviour, regression
  - `test_create_suburb_success`
  - `test_create_suburb_duplicate_returns_409`
  - `test_update_suburb_name_and_postcode`
  - `test_update_suburb_name_collision_returns_409`
  - `test_delete_suburb_success`
  - `test_delete_suburb_in_use_returns_409`
  - `test_create_suburb_requires_permission`
  - `test_suburb_validation_rejects_unknown_suburb` — form submission with
    a suburb name not in the table returns 422
  - `test_suburb_validation_auto_sets_postcode` — verify `family.postcode`
    is set from `suburb.postcode` after a valid suburb is written

**Frontend tests:**

- `apps/frontend/src/app/(app)/settings/suburbs/page.test.tsx` — new
  - Renders suburb list
  - Add form creates suburb (mocked API)
  - Delete button removes suburb
  - Permission gate works
- `apps/frontend/src/components/suburb-input.test.tsx` — new or update
  - Selection from list sets suburb name via onChange
  - Read-only postcode display shows the selected suburb's postcode
  - Free-typed value not in list is rejected on blur
  - Type-ahead filtering works

### Commit 7 — `chore: update API contracts`

Regenerate OpenAPI spec and TypeScript types.

- `packages/api-contracts/openapi.json` — regenerate
- `packages/api-contracts/openapi-types.ts` — regenerate

---

## 4. Migration numbering

This plan's commit 1 uses `0132_suburb_manage_permission`, the next available
after `0131_canonical_centre_codes`. The data correction plan
(`data-correction-plan.md`) uses `0133` for its migration and can land before
or after this plan.

If other work lands on `main` before this branch and takes `0132`, this
migration gets renumbered per REPO_GOVERNANCE.md (never renumber published
revisions).

---

## 5. Permission model

| Permission | Module | Description |
|-----------|--------|-------------|
| `suburb.manage` | `suburb` | Create, edit and remove suburbs from the canonical list |

Assigned by default to every role that currently holds `document_type.manage`,
on the reasoning that both are reference-data administration permissions and the
same users who manage document types should manage suburbs.

---

## 6. Risk assessment

| Risk | Mitigation |
|------|-----------|
| Enforced selection breaks a form where existing suburb value is missing from list | Verified: 0 unmatched records in family (323) or sangat_address (4,966). No data breakage. |
| User types a suburb that genuinely does not exist in the list | 422 error with an actionable message directing them to ask an admin to add it. Settings page is the escape hatch. |
| Postcode in suburb table is null or wrong for a suburb | Admin corrects via Settings → Suburbs. Backend logs a warning when `suburb.postcode` is null at validation time so data quality issues surface early. |
| Deleting a suburb that is in use | DELETE endpoint checks for references in `family` and returns 409 with a clear message. `sangat_address` is not checked — it is legacy/read-only; the related data-correction plan may backfill it into `family`, but it is not an implementation prerequisite. |
| Concurrent suburb list changes while a form is open | `useSuburbs` cache has `staleTime: CACHE_POLICY.longReference`. After an admin adds a suburb, other users see it on next page load or cache expiry. Acceptable for reference data. |

---

## 7. Acceptance criteria

1. `GET /suburbs?state=VIC` returns the full list of suburbs for that state without IDs (existing, unchanged).
2. `GET /suburbs/manage?state=VIC` returns the same list with IDs included (requires `suburb.manage`).
3. `POST /suburbs` with `{name: "Newtown", state: "VIC", postcode: "3220"}` creates a suburb; duplicate returns 409.
4. `PATCH /suburbs/{id}` updates name and/or postcode.
5. `DELETE /suburbs/{id}` removes a suburb not referenced by any `family` record; 409 if in use.
6. All CRUD operations require `suburb.manage` permission; 403 without it.
7. All CRUD operations create audit log entries.
8. Settings → Suburbs page is visible only to users with `suburb.manage`.
9. Settings page shows the full suburb list filtered by state, with add/edit/remove controls.
10. On sangat and sevadar forms, the suburb field only accepts values from the canonical list (dropdown selection, no free text).
11. Selecting a suburb displays the postcode in a read-only field. The backend auto-sets `family.postcode` from `suburb.postcode` — the end user cannot override this.
12. Submitting a form with a suburb not in the canonical list returns 422 with an actionable message.
13. All backend tests pass, including new suburb-specific tests.
14. Frontend tests cover the settings page and the enforced suburb input component.
15. API contracts are regenerated and match the new endpoints.

---

## 8. Guidance for the implementing agent

Answers to pending clarification questions raised during review.

### 8.1 Canonical data source

Use the **current legacy data baseline** — the 3,004 suburbs already seeded
from `configmgmt_address` via the legacy migration. The user confirmed this
list is "quite accurate from their pov". No external data source (Australia
Post, ABS) is needed. Normalisation (trimming whitespace, consistent
capitalisation) may be applied during seeding but no records should be added or
removed from the canonical set.

### 8.2 Reference reconciliation

**Canonical table only** — the 0 unmatched records in both `family` (323) and
`sangat_address` (4,966) confirm that every stored suburb value already matches
the canonical list. No reconciliation pass or data repair is needed.

### 8.3 Postcode persistence model

When a suburb is selected on a form, the backend looks up `suburb.postcode` and
writes it to `family.postcode` automatically (see commit 3,
`validate_and_resolve_suburb()`). The frontend never sends a postcode value for
family-level suburb writes. The frontend displays the postcode read-only for
user confirmation, derived from the `useSuburbs()` response — but the backend
is the authoritative writer.

### 8.4 Missing state inference

Suburb is unique within a state (`UNIQUE(name, state)`). The `state` value on
forms should come from the user's current centre context (each centre has a
state). If a form does not have an explicit state field, infer it from the
centre's state via `useCentre()`. The `useSuburbs(state)` hook already filters
by state, so the dropdown only shows suburbs for the relevant state.

### 8.5 Form flow summary

For clarity, the end-to-end flow is:

1. User opens sangat/sevadar form → centre state is known from context
2. `useSuburbs(centreState)` loads the suburb list for that state
3. User types in the suburb combobox → list filters by type-ahead
4. User selects a suburb from the dropdown → `onChange(suburbName)` fires
5. Component displays the selected suburb's postcode in a read-only field
6. User submits the form → frontend sends `{ suburb: "Albanvale" }` (no
   postcode in the payload)
7. Backend calls `validate_and_resolve_suburb(db, "Albanvale", "VIC")` →
   returns postcode `"3021"` (or 422 if not found)
8. Backend writes `family.suburb = "Albanvale"`, `family.postcode = "3021"`

### 8.6 What the end user cannot do

To make this "absolutely idiot proof" (user's words):

- **Cannot type a suburb not in the list** — combobox enforces selection, blur
  clears invalid input
- **Cannot edit the postcode** — read-only display on forms, derived from suburb
  table
- **Cannot add new suburbs from forms** — no free text, no "add new" option
- **Can only add suburbs via Settings → Suburbs** — gated by `suburb.manage`
  permission, controlled by role assignment per centre's workflow
