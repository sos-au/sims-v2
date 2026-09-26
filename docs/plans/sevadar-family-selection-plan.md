# Sevadar registration — family selection consistency

**Goal:** Add family search/select to the sevadar registration form so it
matches the sangat form workflow. Operators can join an existing family or
create a new one, preventing duplicate single-person families.

**Status:** Commits 1–4 implemented. Commits 5–6 (edit form) draft —
pending user approval.

---

## 1. Problem statement

The sangat "add person" form (`/sangat/new`) offers two family options:

- **Join existing family** — search by suburb or member name, select from
  dropdown. Suburb comes from the selected family.
- **Create new family** — enter a suburb. A single-person family is created.

The sevadar "add sevadar" form (`/sevadars/new`) has no family selection. It
always creates a new single-person family from the suburb field. If a sevadar
being registered already has family members in the system, a duplicate family
is created instead of linking to the existing one.

Both forms create a sangat person. The family workflow should be identical.

---

## 2. Current code paths

### 2.1 Sangat form (the correct pattern)

**Frontend** (`app/(app)/sangat/new/page.tsx`):
- `useFamilies({ centreId, search })` — queries `GET /families?centre_id=&search=`
- Family search input with debounced lookup
- `<select>` with "Create new one-person family…" + existing family options
- When "existing" selected: suburb display shows the family's suburb (read-only)
- When "new" selected: `SuburbInput` combobox appears
- Sends either `{ family_id: "..." }` or `{ family: { suburb: "..." } }`

**Backend** (`app/api/routes/sangat.py`):
- `SangatCreate2` schema: mutually exclusive `family_id` (str) or
  `family` (`FamilyCreateInline` with required suburb)
- Validator `_require_family_choice()` enforces one-of
- Route handler: if `family_id` → validate it exists for the centre, link;
  if `family` → `create_family()` + `link_sangat_to_family()`

### 2.2 Sevadar form (current — missing family selection)

**Frontend** (`app/(app)/sevadars/new/page.tsx`):
- Flat `suburb` field in the form — always visible, required for new persons
- No family search, no `useFamilies` hook
- Sends `{ suburb: "..." }` as a top-level field
- When `sangatId` is present (prefill from sangat profile), suburb is skipped
  (person already has a family)

**Backend** (`app/api/routes/sevadars.py`):
- `SevadarRegister` schema: `suburb: Optional[str]` as a flat field, no
  `family_id` option
- Route handler (line 2549–2607): always calls `create_family()` +
  `link_sangat_to_family()` for new sangat; never links to an existing family
- When `sangat_id` is supplied (existing person): calls
  `set_family_suburb_for_sangat()` if suburb provided, or checks the person
  already has a family

---

## 3. Solution design

Bring the sevadar form's family handling in line with the sangat form. Reuse
the same components and the same backend pattern.

### 3.1 Backend — add `family_id` to `SevadarRegister`

Add an optional `family_id` field. The existing `suburb` field remains for the
"create new family" path. Validation:

- If `family_id` is provided: skip `create_family()`, validate the family
  exists for the centre, call `link_sangat_to_family()`. Suburb from the
  request body is ignored (family already has suburb data).
- If `family_id` is not provided and this is a new sangat (no `sangat_id`):
  `suburb` is required, `create_family()` is called (current behaviour).
- If `sangat_id` is provided (existing person): current behaviour unchanged —
  the person already has a family.

This is the same logic the sangat route uses, adapted to the
`SevadarRegister` schema's flat structure (no nested `family` object needed —
the sevadar form only needs `family_id` or `suburb`, never both).

### 3.2 Frontend — add family search/select to the form

Replicate the family selection pattern from `/sangat/new`:

1. Add `useFamilies` hook import (already exists in `sangat-api.ts`)
2. Add `familyOptionLabel` import (already exists in `family-utils.ts`)
3. Add family search input + debounced lookup (same pattern as sangat form)
4. Add `<select>` with "Create new one-person family…" + existing family
   results
5. When "existing family" selected: hide the suburb input, show the family's
   suburb as read-only text
6. When "new family" selected: show the suburb input (current behaviour)
7. Send `family_id` in the registration payload when an existing family is
   selected; send `suburb` when creating new

**`sangatId` prefill path:** When the form is opened from a sangat profile
(`?sangat_id=...`), the person already has a family. The family search section
is hidden entirely (current behaviour — suburb field is already skipped). No
change needed for this path.

**UI implementation rule:** Use `/impeccable` skill to ensure alignment with
the app's design system.

---

## 4. Commit plan

Feature branch `feat/sevadar-family-selection`. Atomic commits, Conventional
Commits format.

### Commit 1 — `feat: accept family_id on sevadar registration` ✅

**Backend changes only.**

**Schema change** (`SevadarRegister` in `app/api/routes/sevadars.py`):
- Add `family_id: Optional[str] = None`
- Add validator: when creating a new sangat (no `sangat_id`), require either
  `family_id` or a non-empty `suburb` (but not both)

**Route handler change** (register endpoint, ~line 2549):
- If `body.family_id`: validate the family exists for the centre, call
  `link_sangat_to_family()`, skip `create_family()`
- If no `body.family_id` and no `body.sangat_id`: existing path — require
  suburb, create family (unchanged)

**Files:**
- `apps/backend/app/api/routes/sevadars.py` — edit

### Commit 2 — `feat: family search on sevadar registration form` ✅

**Frontend changes only.**

**Mandatory:** Use `/impeccable` skill before writing any UI code.

Add the family search/select widget to the sevadar form, matching the sangat
form's implementation.

**State additions:**
- `familySearchInput`, `familySearch` (debounced)
- `familyMode`: `"new"` | `"existing"`
- `familyId`: selected family ID
- `selectedFamily`: `FamilyItem | null`

**UI additions** (inserted between "Personal details" card and suburb field):
- Family search input: "Search suburb or member name"
- Family results `<select>`: "Create new one-person family…" + results
- When existing selected: read-only suburb display from the selected family
- When new selected: `SuburbInput` combobox (current behaviour)

**Payload change:**
- When `familyMode === "existing"`: add `family_id` to registration payload,
  omit `suburb`
- When `familyMode === "new"`: send `suburb` (current behaviour), omit
  `family_id`

**`canSave` logic update:**
- When `sangatId` present: no change (suburb already optional)
- When no `sangatId` and `familyMode === "existing"`: require `familyId`
- When no `sangatId` and `familyMode === "new"`: require suburb (current)

**Hidden when `sangatId` is present:** The entire family selection section is
hidden when editing an existing sangat person (they already have a family).
This matches current behaviour where the suburb field is already skipped.

**Files:**
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx` — edit

### Commit 3 — `test: sevadar registration family selection` ✅

**Backend test:**
- `test_register_with_family_id_links_to_existing` — registration with
  `family_id` links the new sangat to the existing family, no new family
  created
- `test_register_with_family_id_and_suburb_rejected` — providing both is
  rejected
- `test_register_without_family_id_creates_family` — current behaviour
  preserved
- `test_register_with_invalid_family_id_rejected` — non-existent or
  wrong-centre family_id returns 422

**Files:**
- `apps/backend/app/tests/test_sevadar_register.py` — edit or new

### Commit 4 — `chore: update API contracts` ✅

Regenerated OpenAPI spec and TypeScript types. `SevadarUpdate` type now
includes `family_id?: string | null`.

- `packages/api-contracts/openapi.json` — regenerated
- `packages/api-contracts/openapi-types.ts` — regenerated

---

## 4b. Edit form commits (new scope)

The sevadar edit form (`/sevadars/[sevadarId]/edit`) has the same gap the
registration form had: no family search/select, and the suburb validation
blocks ALL saves when the suburb field is empty — even changes to unrelated
fields like name, email, or status.

The backend already handles `family_id` on the `SevadarUpdate` schema (added
in commit 1's contract regeneration). The update endpoint validates the family
and re-links the sangat. **No backend changes are needed** — this is a
frontend-only change.

### Current edit form behaviour (the problem)

1. **Household section** (`edit/page.tsx` lines 588–612): Family is a
   read-only text display (`s.family_label || "No family assigned"`). Suburb is
   an editable `SuburbInput`.
2. **Validation** (line 324): `if (!(form.suburb ?? "").trim()) return
   toast.error("Suburb is required for the household.");` — blocks every save
   when suburb is empty, regardless of whether the sevadar already has a
   family.
3. **"Manage family membership"** link (lines 614–620): redirects to the
   sangat edit page, but does not bypass the validation above.

### Commit 5 — `feat: family search on sevadar edit form`

**Frontend changes only.**

**Mandatory:** Use `/impeccable` skill before writing any UI code.

Add the family search/select widget to the sevadar edit form's Household
section, replicating the pattern from the registration form (`sevadars/new`).

**Helper addition** (`app/frontend/src/lib/family-utils.ts`):
- Add `familyItemFromSevadar(sevadar)` — builds a minimal `FamilyItem` from
  `SevadarDetail` fields (`family_id`, `family_label`, `suburb`, `centre_id`,
  `first_name`, `last_name`). Unlike `familyItemFromSangat`, this does not
  require a `household` array (which `SevadarDetail` lacks). Used to seed the
  initial selected family in the dropdown.

**State additions** (same pattern as the registration form):
- `familySearchInput: string` — raw search input value
- `familySearch: string` — debounced search value (250 ms timer)
- `familyMode: "existing" | "new"` — default:
  `s.family_id ? "existing" : "new"`
- `familyId: string` — default: `s.family_id ?? ""`
- `selectedFamily: FamilyItem | null` — default:
  `familyItemFromSevadar(sevadar)`

**Hook addition:**
- `useFamilies({ centreId, search: familySearch, limit: 50 })` — same hook
  already used on the registration form, imported from `sangat-api.ts`

**Computed values** (same logic as registration form):
- `familyOptions` — ensures selected family appears in dropdown even when not
  in search results
- `selectedFamilyForCentre` — guards against centre mismatch
- `currentFamilyMode` — resolved mode after centre validation
- `currentFamilyId` — resolved family ID
- `familyLookupPending`, `familySelectDisabled` — loading/error guards

**Household section UI replacement** (lines 580–621):
Replace the current read-only family display + SuburbInput + "Manage family
membership" link with the family search/select widget matching the
registration form:

1. "Find existing family" search input with debounced lookup
2. Family `<select>` with "Create new one-person family…" + existing family
   options (using `familyOptionLabel` from `family-utils.ts`)
3. Search status messages (count, loading, error + retry)
4. When `currentFamilyMode === "new"`: show `SuburbInput` (editable, required)
5. When `currentFamilyMode === "existing"`: show suburb read-only from the
   selected family
6. Remove the "Manage family membership" link (no longer needed — family
   changes happen directly on this form)

**Validation fix** (line 323–325):
Replace:
```ts
if (!(form.suburb ?? "").trim())
  return toast.error("Suburb is required for the household.");
```
With:
```ts
if (currentFamilyMode === "existing") {
  if (familyLookupError)
    return toast.error(
      "Existing family lookup unavailable. Retry before selecting a family.",
    );
  if (!currentFamilyId)
    return toast.error("Select an existing family.");
} else if (!(form.suburb ?? "").trim()) {
  return toast.error("Suburb is required for a new family.");
}
```
This matches the registration form's validation logic exactly.

**Payload change** (line 345 area):
Add family selection fields to the `SevadarUpdate` payload:
```ts
const payload: SevadarUpdate = {
  ...form,
  // When switching family: send family_id, omit suburb (new family has its
  // own suburb). When keeping current family or creating new: send suburb,
  // omit family_id (suburb updates the existing family or creates one).
  ...(currentFamilyMode === "existing" && currentFamilyId !== s.family_id
    ? { family_id: currentFamilyId, suburb: undefined }
    : {}),
  ...(currentFamilyMode === "new"
    ? { suburb: form.suburb, family_id: undefined }
    : {}),
  // Same family, suburb may have been edited — form.suburb is already in
  // the spread above, backend's set_family_suburb_for_sangat handles it.
  title: form.title || null,
  ...
};
```

**Files:**
- `apps/frontend/src/lib/family-utils.ts` — edit (add `familyItemFromSevadar`)
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx` — edit

### Commit 6 — `test: sevadar edit form family selection`

**Frontend smoke test or manual test checklist** — the backend paths are
already covered by commit 3's tests (same `family_id` field, same update
endpoint handler).

Verify:
- Edit form loads with current family pre-selected in the dropdown
- Suburb field shows the family's current suburb
- Changing suburb and saving updates the family's suburb (no family change)
- Searching and selecting a different family saves correctly (re-links sangat)
- Selecting "Create new one-person family" and entering suburb saves correctly
- Saving other fields (name, email, status) works when suburb is empty and
  person already has a family
- The `canSave` / submit button state reflects the new validation rules

**Files:**
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx` — verified
  by manual testing or Playwright if available

---

## 5. Scope boundary

**In scope:**
- `family_id` field on `SevadarRegister` schema ✅ (commits 1–4)
- Family search/select UI on `/sevadars/new` ✅ (commits 1–4)
- Conditional suburb display based on family selection mode ✅ (commits 1–4)
- Backend validation: `family_id` XOR `suburb` for new sangat ✅ (commits 1–4)
- Tests for the registration path ✅ (commits 1–4)
- Family search/select UI on `/sevadars/[sevadarId]/edit` (commits 5–6)
- `familyItemFromSevadar` helper in `family-utils.ts` (commit 5)
- Edit form suburb validation fix — no longer blocks saves for unrelated
  fields (commit 5)
- Edit form payload sends `family_id` when family changed (commit 5)

**Out of scope:**
- Sangat form — already has the correct workflow, no changes
- Family management / reassignment — separate concern
- No migration needed — this is a code-only change (schema + UI)

---

## 6. Risk assessment

| Risk | Mitigation |
|------|-----------|
| Operator selects wrong family | Same risk exists on the sangat form today. Family search shows suburb + member names for disambiguation. The `familyOptionLabel` helper is reused for consistent display. |
| Duplicate family still possible if operator picks "new" | This is by design — "new family" is a valid choice when the person genuinely has no family in the system. The improvement is that the option to join an existing one is now available. |
| `sangatId` prefill path regression | No change to this path — family selection section is hidden when `sangatId` is present (same as current suburb field skip). |
| Edit form: initial family label is approximate | `familyItemFromSevadar` builds a minimal `FamilyItem` without the full member list (SevadarDetail lacks `household`). The dropdown label shows the sevadar's name and suburb but not all family members. Once the user searches, full `FamilyItem` objects from the API replace it. Acceptable trade-off — avoids an extra API call on every edit form load. |
| Edit form: suburb edit updates all family members' suburb | This is the existing behaviour. Suburb is stored at the family level — editing it on any member's profile changes it for the whole family. The edit form's Household section already states "Household membership is shared with the Sangat profile." |
| Edit form: orphan sevadar (no family) | `set_family_suburb_for_sangat` handles this — when the sangat has no family link, it creates a new family and links them. The edit form defaults to `familyMode = "new"` for orphans, showing the suburb input (required). |

---

## 7. Acceptance criteria

### Registration form (commits 1–4) ✅

1. On the sevadar registration form (no `sangatId`), the operator can search
   for an existing family by suburb or member name.
2. Selecting an existing family shows the family's suburb read-only and hides
   the suburb input.
3. Selecting "Create new one-person family" shows the suburb input (current
   behaviour).
4. Submitting with an existing family links the new sangat to that family —
   no new family row is created.
5. Submitting with a new family creates a single-person family with the
   entered suburb (current behaviour preserved).
6. Providing both `family_id` and `suburb` is rejected by the backend.
7. The `sangatId` prefill path (creating sevadar from sangat profile) works
   unchanged — family selection section is not shown.
8. The family search/select widget matches the sangat form's look and feel.
9. All existing sevadar registration tests continue to pass.
10. API contracts are regenerated.

### Edit form (commits 5–6)

11. On the sevadar edit form, the Household section shows the same family
    search/select widget as the registration form.
12. The edit form loads with the sevadar's current family pre-selected in the
    dropdown and the current suburb displayed.
13. An operator can search for and select a different family. Saving re-links
    the sangat to the newly selected family.
14. An operator can select "Create new one-person family," enter a suburb, and
    save. The backend creates a new family and links the sangat to it.
15. When the current family is kept selected, editing the suburb and saving
    updates the family's suburb (existing behaviour, now accessible through
    the widget).
16. Saving changes to unrelated fields (name, email, status, etc.) is no
    longer blocked when the suburb field is empty and the sevadar already has
    a family.
17. An orphan sevadar (no family assigned) defaults to "Create new one-person
    family" mode with the suburb input required.
18. The family search/select widget matches the registration form's look and
    feel (same components, same layout).
19. All existing sevadar edit tests continue to pass.
