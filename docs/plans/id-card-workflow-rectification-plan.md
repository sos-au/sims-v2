# ID Card Workflow Rectification Plan

**Status:** DRAFT — awaiting owner approval  
**Author:** uk (via investigation agent)  
**Date:** 2026-09-23  
**Branch:** `fix/id-card-workflow-rectification`  
**Base:** current `main` HEAD

---

## 1. Problem Statement

The ID card printing workflow is broken and overengineered. The immediate error is "No approved ID-card template is configured for this centre" because `id_card_template` is an empty database table that only gets populated by fixture seeding or the centre creation API — neither of which runs during Alembic migrations. Beyond that, the workflow has accumulated unnecessary complexity: automated status transitions the owner did not want, a batch re-download system that is not needed, status enums that add no value, and a placeholder photo backend that was never exposed in the frontend.

## 2. Owner's Design Intent (verbatim requirements)

1. Every new sevadar automatically gets a QR code — no manual buttons.
2. All cards get listed in the ID card screen. Operator selects rows to print using checkboxes with search. Selections survive search and filter changes — searching for a new name does not clear previously ticked rows. Simple React state (`Set<string>`), nothing stored in browser storage.
3. **No automatic status changes** when the operator selects PDF print or Badgy print.
4. The same list provides bulk actioning for the operator to mark cards as printed, distributed, or whatever.
5. Templates are shipped code, not centre-level config. The template has been finalised.
6. Placeholder photo printing must be available in the frontend.

## 3. Scope

This plan covers 9 work packages. No commits until the owner has tested and validated all changes. When committing is approved, each work package becomes a single commit via `/caveman-commit`. UI changes must use `/impeccable` skill.

---

## Work Package 1: Make template a code-level constant

**Why:** The `id_card_template` table, `get_approved_template()` query, template CRUD API, approval workflow, and fixture seeding are all unnecessary. The template values are identical for every centre and have been finalised.

### 1.1 Create a frozen dataclass in `id_card_paper_print.py`

Replace the database query with a code constant:

```python
# apps/backend/app/services/id_card_paper_print.py

from dataclasses import dataclass

@dataclass(frozen=True)
class ApprovedTemplate:
    """Finalised card template — shipped as code, not centre config."""
    template_key: str = "PERMANENT"
    version: str = "v1"
    sos_label: str = "SOS"
    return_address_label: str = "If lost/found, please return to:"
    badgy_barcode_template: str = "{token}"
    badgy_local_root: str = r"C:\SIMS-CardPrint"
    card_id_column: str = "Text5"

APPROVED_TEMPLATE = ApprovedTemplate()
```

### 1.2 Replace `get_approved_template()` 

Change the function to return the code constant instead of querying the database:

```python
def get_approved_template() -> ApprovedTemplate:
    """Return the finalised card template. No database query needed."""
    return APPROVED_TEMPLATE
```

Update **every caller** — the function currently takes `(db, *, centre_id)`. Remove both parameters. Callers to update:

| File | Function | Line (approx) |
|------|----------|---------------|
| `id_card_paper_print.py` | `validate_paper_print_preflight()` | 112 |
| `id_card_paper_print.py` | `paper_print_selection_revision()` | 393 |
| `id_card_paper_print.py` | `_prepare_existing_print_batch()` | 609 |
| `id_card_paper_print.py` | `prepare_print_batch()` | 829 |

### 1.3 Update `validate_paper_print_preflight()`

Remove the template database query. Use `APPROVED_TEMPLATE` directly. Keep the centre existence check and the `validate_template_fields()` call (update it to accept `ApprovedTemplate`).

### 1.4 Update `id_card_badgy.py`

`validate_template_fields()` currently takes an `IdCardTemplate` model. Change it to accept `ApprovedTemplate` (same field names, so minimal change).

### 1.5 Update `template_snapshot_hash()`

Change to accept `ApprovedTemplate` instead of `IdCardTemplate`.

### 1.6 Remove template CRUD API routes

In `apps/backend/app/api/routes/id_cards.py`, remove:
- `POST /templates` (create template) — approx lines 143-218
- `PUT /templates/{template_id}/approve` (approve template) — approx lines 222+
- `GET /templates` (list templates)
- Any template-related imports and schemas

### 1.7 Remove `create_default_template()` function

Delete from `id_card_paper_print.py`. Remove calls from:
- `apps/backend/app/fixtures.py` (`seed_reference_data()`)
- `apps/backend/app/api/routes/centres.py` (centre creation endpoint)

### 1.8 Update `persist_print_batch()`

The `IdCardBatch` model has `template_id` (FK to `id_card_template`). Set it to `None` for new batches. The composite FK `(template_id, centre_id)` is nullable, so this works. Store `template_version` and `template_hash` from the code constant for traceability.

### 1.9 Do NOT drop the `id_card_template` table

The table and FK can stay for now (existing batch rows may reference it). Just stop reading from or writing to it. A future migration can drop it after all references are cleared.

### 1.10 Update tests

Any test that creates templates via `create_default_template()` must be updated. Search for `create_default_template` and `get_approved_template` in `apps/backend/app/tests/`.

**Files touched:**
- `apps/backend/app/services/id_card_paper_print.py`
- `apps/backend/app/services/id_card_badgy.py`
- `apps/backend/app/api/routes/id_cards.py`
- `apps/backend/app/api/routes/centres.py`
- `apps/backend/app/fixtures.py`
- `apps/backend/app/tests/test_id_card_paper_print.py`
- `apps/backend/app/tests/test_id_cards_register.py`

---

## Work Package 2: Remove automatic status transitions on download

**Why:** Owner explicitly stated "No automatic status changes of the card rows once someone selects PDF print or Badgy print."

### 2.1 Remove DRAFT→READY transition in `persist_print_batch()`

In `apps/backend/app/services/id_card_paper_print.py`, lines 1126-1142, remove the entire block:

```python
# DELETE THIS BLOCK:
live_card = db.get(IdCard, card.card_id)
if live_card is not None and live_card.status == IdCardStatus.DRAFT:
    id_card_service.transition_id_card(
        db,
        card_id=card.card_id,
        body=IdCardTransition(
            to_status=IdCardStatus.READY,
            reason="Print output downloaded",
        ),
        actor_id=actor_id,
        allow_revoke=False,
        source=IdCardEventSource.SYSTEM,
        commit=False,
    )
```

### 2.2 Update the docstring

The module docstring at the top of `id_card_paper_print.py` says "Successful download advances DRAFT cards to READY". Remove that sentence.

### 2.3 Update frontend messaging

In `apps/frontend/src/app/(app)/id-cards/print/page.tsx`:
- Line 405: Remove "Download PDF or Badgy marks them READY — not yet Printed."
- Line 45: Remove the `notSelectableReason` check that blocks READY cards with "Output downloaded — mark Printed after physical print". READY cards should be selectable for re-printing.

### 2.4 Update tests

Tests that assert DRAFT→READY transition after download must be updated or removed.

**Files touched:**
- `apps/backend/app/services/id_card_paper_print.py`
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx`
- `apps/backend/app/tests/test_id_card_paper_print.py`

---

## Work Package 3: Simplify ID card status enums

**Why:** Owner explicitly stated these statuses are not needed. The workflow should be: DRAFT → PRINTED → ACTIVE (with end-of-life states DAMAGED, REVOKED, RETURNED).

### 3.1 Remove these statuses from `IdCardStatus`

- `READY` — no longer needed (no auto-transition to it)
- `PRINT_FAILED` — can be handled by staying in DRAFT
- `DISTRIBUTION_PENDING` — unnecessary granularity
- `VOID` — unnecessary; REVOKED serves the same purpose for cancellation
- `REPLACED` — unnecessary; `replace_id_card()` flow will use REVOKED for the old card

**Remaining 6 statuses:** DRAFT, PRINTED, ACTIVE, DAMAGED, REVOKED, RETURNED

### 3.2 Simplify `ALLOWED_TRANSITIONS` in `id_cards.py`

New transition map:

```python
ALLOWED_TRANSITIONS = {
    IdCardStatus.DRAFT: frozenset({IdCardStatus.PRINTED, IdCardStatus.REVOKED}),
    IdCardStatus.PRINTED: frozenset({IdCardStatus.ACTIVE, IdCardStatus.REVOKED}),
    IdCardStatus.ACTIVE: frozenset({IdCardStatus.REVOKED, IdCardStatus.DAMAGED, IdCardStatus.RETURNED}),
    IdCardStatus.DAMAGED: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.RETURNED: frozenset({IdCardStatus.REVOKED}),
    IdCardStatus.REVOKED: frozenset(),
}
```

### 3.3 Remove corresponding `IdCardEventType` values

Remove: `MARKED_READY`, `PRINT_FAILED`, `DISTRIBUTION_STARTED`, `VOIDED`, `REPLACED`. Keep `MARKED_PRINTED`.

### 3.4 Update `EVENT_FOR_STATUS` mapping

Remove the entries for all deleted statuses (READY, PRINT_FAILED, DISTRIBUTION_PENDING, VOID, REPLACED).

### 3.5 Update `LIVE_ID_CARD_STATUSES`

New value: `frozenset({IdCardStatus.DRAFT, IdCardStatus.PRINTED, IdCardStatus.ACTIVE, IdCardStatus.DAMAGED})`

### 3.6 Update `replace_id_card()` in `id_cards.py`

The function currently sets the old card's status to `REPLACED`. Change it to `REVOKED` with reason "Replaced by reissue".

### 3.7 Update `STATUS_OPTS` in frontend

In `apps/frontend/src/app/(app)/id-cards/page.tsx`, remove `"READY"`, `"PRINT_FAILED"`, `"DISTRIBUTION_PENDING"`, `"VOID"`, `"REPLACED"` from the filter dropdown. Keep only: DRAFT, PRINTED, ACTIVE, DAMAGED, REVOKED, RETURNED.

### 3.8 Update `NEEDS_PRINT_STATUSES` in print page

In `apps/frontend/src/app/(app)/id-cards/print/page.tsx`, change to show DRAFT cards only (not READY/PRINT_FAILED since they no longer exist).

### 3.9 Write a data migration

Create an Alembic migration that:
- Updates any existing `READY` cards to `DRAFT`
- Updates any existing `PRINT_FAILED` cards to `DRAFT`
- Updates any existing `DISTRIBUTION_PENDING` cards to `PRINTED`
- Updates any existing `VOID` cards to `REVOKED`
- Updates any existing `REPLACED` cards to `REVOKED`
- Updates corresponding event records if needed

**IMPORTANT:** This migration must be safe for databases that have no cards in these statuses (which includes the dev database). Use `UPDATE ... WHERE status IN (...)`.

### 3.10 Update `statusKind()` in frontend

Remove the branches for all deleted statuses (READY, PRINT_FAILED, DISTRIBUTION_PENDING, VOID, REPLACED).

### 3.11 Remove bulk VOID restriction and references

- Remove the `IdCardBulkTransition` model validator that enforced VOID-only bulk actions (since VOID no longer exists)
- Update the "Void selected" button label in the register to "Revoke selected" or a generic bulk action dropdown
- Update any toast messages or error text that mentions "void"

### 3.12 Update tests

All tests referencing READY, PRINT_FAILED, DISTRIBUTION_PENDING, VOID, REPLACED must be updated.

**Files touched:**
- `apps/backend/app/models/id_card.py`
- `apps/backend/app/services/id_cards.py`
- `apps/backend/app/services/id_card_paper_print.py`
- `apps/backend/app/alembic/versions/NNNN_simplify_id_card_statuses.py` (new)
- `apps/frontend/src/app/(app)/id-cards/page.tsx`
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx`
- `apps/backend/app/tests/test_id_cards_register.py`
- `apps/backend/app/tests/test_id_card_paper_print.py`

---

## Work Package 4: Remove batch re-download functionality

**Why:** Owner does not want this feature.

### 4.1 Remove `_prepare_existing_print_batch()` from `id_card_paper_print.py`

Delete the entire function (lines 586-770). It is only called when `batch_id` is provided.

### 4.2 Remove `batch_id` parameter from `prepare_print_batch()`

Remove the `batch_id` parameter and the early-return branch that calls `_prepare_existing_print_batch()`.

### 4.3 Remove `batch_id` from `render_paper_print()` and `render_badgy_print()`

Remove the parameter and stop passing it through.

### 4.4 Remove `batch_id` from `PaperPrintRequest` schema

In `apps/backend/app/models/id_card.py`, remove `batch_id` from the `PaperPrintRequest` model.

### 4.5 Remove `list_print_batches()` function

Delete from `id_card_paper_print.py`.

### 4.6 Remove batch listing API endpoint

In `apps/backend/app/api/routes/id_cards.py`, remove the GET endpoint that returns `IdCardBatchRead` list.

### 4.7 Remove batch re-download UI from frontend

In `apps/frontend/src/app/(app)/id-cards/print/page.tsx`:
- Remove the "Previous generated batches" section (lines 468-532)
- Remove `useIdCardBatches` hook usage
- Remove `onBatchDownload()` function
- Remove `badgyPassword` state related to batch re-download
- Remove `batchId` state

### 4.8 Update API client

In `apps/frontend/src/lib/id-cards-api.ts`, remove `useIdCardBatches` hook and `IdCardBatchRead` type if no longer needed.

**Files touched:**
- `apps/backend/app/services/id_card_paper_print.py`
- `apps/backend/app/models/id_card.py`
- `apps/backend/app/api/routes/id_cards.py`
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx`
- `apps/frontend/src/lib/id-cards-api.ts`

---

## Work Package 5: Enable bulk actions beyond VOID on the ID cards register

**Why:** Owner wants the ID cards list to provide bulk actioning for printed, distributed, etc.

### 5.1 Remove the VOID-only validator

In `apps/backend/app/models/id_card.py`, remove the `validate_bulk_status` model validator on `IdCardBulkTransition` that enforces `VOID` only:

```python
# DELETE:
@model_validator(mode="after")
def validate_bulk_status(self) -> "IdCardBulkTransition":
    if self.to_status != IdCardStatus.VOID:
        raise ValueError("Bulk transition currently supports VOID only.")
    return self
```

### 5.2 Update the bulk transition UI on `/id-cards`

In `apps/frontend/src/app/(app)/id-cards/page.tsx`:
- Replace the hardcoded "Void selected" button with a dropdown or button group that offers the valid transitions for the selected cards' current status.
- Minimum viable: Add "Mark Printed", "Mark Active" (with handover details), and "Revoke" buttons.
- The `voidReason` input should become a generic `reason` input.
- All references to "void" in UI text should be changed to "revoke".

### 5.3 Backend: Allow bulk PRINTED and ACTIVE transitions

The `bulk_transition_id_cards()` function in `id_cards.py` already iterates and calls `transition_id_card()` per card. Once the validator is removed, it works for any valid transition. The only issue is ACTIVE requires `handover` data — the bulk transition schema may need an optional `handover` field.

### 5.4 Update `IdCardBulkTransition` schema

Add optional `handover` field matching `IdCardTransition`:

```python
class IdCardBulkTransition(SQLModel):
    card_ids: list[str] = Field(min_length=1)
    to_status: IdCardStatus
    reason: str = Field(min_length=1, max_length=500)
    handover: Optional[IdCardHandover] = None
```

**Files touched:**
- `apps/backend/app/models/id_card.py`
- `apps/backend/app/services/id_cards.py`
- `apps/frontend/src/app/(app)/id-cards/page.tsx` (use `/impeccable`)
- `apps/frontend/src/lib/id-cards-api.ts`

---

## Work Package 6: Add placeholder photo selection to the print frontend

**Why:** Backend support exists (assets, service, permission gate) but frontend was never built. Owner explicitly asked for this.

### 6.1 Add placeholder photo UI to the print page

In `apps/frontend/src/app/(app)/id-cards/print/page.tsx`:
- Cards without photos currently show "Missing" and are not selectable.
- Add a "Use placeholder" checkbox or toggle for cards where `has_photo` is false.
- When toggled, add the sevadar ID to a `placeholderSevadarIds` state set.
- Show a reason input when any placeholder is selected (required by backend).
- Gate the placeholder toggle behind the `id_cards.placeholder_photo.approve` permission.

### 6.2 Pass placeholder data to the download call

Update the `onPrint()` function to include `placeholder_sevadar_ids` and `placeholder_reason` in the request body when placeholders are selected.

### 6.3 Update `downloadPaperPrintPdf()` and `downloadBadgyPackage()` in API client

Ensure the API client functions pass `placeholder_sevadar_ids` and `placeholder_reason` fields.

### 6.4 Update selectability logic

Change `notSelectableReason()` to allow cards without photos when the operator has placeholder permission and has toggled the placeholder option.

**Files touched:**
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx` (use `/impeccable`)
- `apps/frontend/src/lib/id-cards-api.ts`

---

## Work Package 7: Simplify the print page to show all cards

**Why:** Owner wants "all the cards gets listed within the ID card screen" — not a filtered subset.

### 7.1 Merge the print page into the main ID cards register

The current architecture has two separate pages:
- `/id-cards` — full register with status filters
- `/id-cards/print` — filtered to DRAFT/READY/PRINT_FAILED only

Owner's intent is one screen. Options:

**Option A (recommended):** Keep both pages but change `/id-cards/print` to show ALL cards (remove the `NEEDS_PRINT_STATUSES` filter). Cards that are not in DRAFT are shown but with disabled checkboxes and a reason tooltip. The print buttons stay at the top.

**Option B:** Move the print buttons into the main `/id-cards` page and delete the print page entirely.

### 7.2 If Option A: Update `NEEDS_PRINT_STATUSES`

Change the filter to show all statuses. Non-DRAFT cards get disabled checkboxes with a reason.

### 7.3 Remove the preflight flow from the sevadars page

In `apps/frontend/src/app/(app)/sevadars/page.tsx`:
- Remove the `handleCardPreflight()` function (lines 328-377)
- Remove the sessionStorage handoff
- Remove the "Card preflight" button from the bulk actions area

In `apps/backend/app/api/routes/bulk_operations.py`:
- Remove `POST /sevadars/bulk/id-card-preflight` endpoint

In `apps/frontend/src/app/(app)/id-cards/print/page.tsx`:
- Remove the sessionStorage handoff reader (`useEffect` that reads `sims.card.handoff`)
- Remove `handoffIds`, `handoffRevision` state
- Remove `handoffOnlyCount` display

### 7.4 Remove `selection_revision` from `PaperPrintRequest`

The revision hash was part of the preflight flow. Remove:
- `selection_revision` field from `PaperPrintRequest`
- `_validate_selection_revision()` helper in `id_cards.py` routes
- `paper_print_selection_revision()` function in `id_card_paper_print.py`
- `expected_selection_revision` parameter from `render_paper_print()` and `render_badgy_print()`

**Files touched:**
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx` (use `/impeccable`)
- `apps/frontend/src/app/(app)/sevadars/page.tsx` (use `/impeccable`)
- `apps/backend/app/api/routes/bulk_operations.py`
- `apps/backend/app/api/routes/id_cards.py`
- `apps/backend/app/services/id_card_paper_print.py`
- `apps/backend/app/models/id_card.py`
- `apps/frontend/src/lib/id-cards-api.ts`
- `apps/frontend/src/lib/id-card-print.ts` (may be removable)

---

## Implementation Order

No commits (local or remote) until owner has tested and validated the functionality.

1. **WP1** — Template as code constant (unblocks printing immediately)
2. **WP2** — Remove auto status transitions
3. **WP3** — Simplify status enums (includes Alembic migration)
4. **WP4** — Remove batch re-download
5. **WP5** — Enable bulk actions beyond VOID
6. **WP7** — Simplify print page and remove preflight
7. **WP6** — Add placeholder photo frontend

WP1 is the critical fix — it unblocks printing. WP2-WP4 are cleanup. WP5-WP7 are workflow improvements. WP8 removes digest complexity. WP9 is a UI rename.

---

## Work Package 8: Remove HMAC digest from QR credentials — store raw tokens

**Why:** The keyed HMAC digest (`hmac(SECRET_KEY, token, sha256)`) makes the system fragile (SECRET_KEY change = all credentials break) and overengineered for this use case. Owner wants this removed. The raw tokens from Django are available in the legacy database for the one-time data migration.

### 8.1 Change `digest_token()` to return the token as-is

In `apps/backend/app/services/qr_credentials.py`:

```python
def digest_token(token: str) -> str:
    """Return the token value for storage. No digest — stored as-is."""
    return token
```

This is a one-line change that makes the entire lookup chain work with raw tokens instead of HMAC digests. All callers (`issue_qr_credential`, `resolve_qr_credential`, migration runner, fixtures) call `digest_token()` and store/compare the result — changing the function changes the behaviour everywhere.

### 8.2 Existing data — out of scope

Overwriting existing HMAC digests with raw token values for centres that have already migrated (currently only Melbourne) is a **separate operational activity** handled outside this plan. The code in this repo serves all Australian centres. No data migration, Alembic migration, standalone script, or environment variable related to HMAC data recovery belongs in the committed codebase.

**Column fit:** `token_digest` is `String(64)`. Legacy tokens = 28 chars. New tokens = 43 chars. Both fit — no schema change needed. Centres that have not yet migrated will store raw tokens directly via `migrate_legacy.py` (line 733: `token_digest=qr`).

### 8.3 Remove SECRET_KEY from the QR digest path

- Remove the `settings.SECRET_KEY` import from `qr_credentials.py`
- Remove `_qr_digest_key_fingerprint()` from `legacy_migration/runner.py`
- Remove `_verify_destination_qr_digest_key()` from `legacy_migration/runner.py`
- Remove the `DESTINATION_QR_DIGEST_KEY_FINGERPRINT` environment variable check
- Update the `migrate_legacy.py` script to store raw tokens directly

### 8.4 Remove QR regenerate/revert buttons from the sevadar profile

Since the digest is gone and tokens are stored raw, "regenerate QR" and "revert QR" buttons are now simpler operations. However, the owner's stated workflow is "every new sevadar automatically gets a QR code — no manual buttons." Review whether the regenerate/revert UI is still needed. If not, remove:

- `useRegenerateQrCode` hook usage from `sevadars/[sevadarId]/page.tsx`
- `useRevertQrCode` hook usage
- The "Regenerate" and "Revert" buttons in the `IdQr` component
- The corresponding API endpoints if no longer needed

### 8.5 Update the `QrCredential` model docstring

Change `"Digest-only QR credential"` to `"QR credential with raw token storage"`.

### 8.6 Update tests

All tests that compute `digest_token()` and expect HMAC output must be updated. Since `digest_token()` now returns the input unchanged, assertions like `assert row.token_digest == digest_token("some-token")` still work — they just compare `"some-token" == "some-token"` instead of comparing HMAC hashes.

### 8.7 Rename column (optional, low priority)

A future migration can rename `token_digest` → `token_value` for clarity. Not required for functionality.

**Files touched:**
- `apps/backend/app/services/qr_credentials.py`
- `apps/backend/app/legacy_migration/runner.py`
- `apps/backend/scripts/migrate_legacy.py`
- `apps/backend/app/models/qr_credential.py` (docstring only)
- `apps/backend/app/fixtures.py`
- No migration or script — data recovery for already-migrated centres is a separate operational activity
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`
- `apps/backend/tests/test_legacy_migration_sevadars.py`
- `apps/backend/tests/test_legacy_migration_cards.py`

---

## Work Package 9: Rename "ID & QR" tab to "ID Card" with card history

**Why:** The profile section is currently called "ID & QR" and shows QR regeneration controls alongside the live card. With the digest removal (WP8) and the simplified workflow, this section should focus on the card lifecycle — showing the history of ID cards for that sevadar, not QR internals.

### 9.1 Rename the tab

In `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`:

- Change the tab label from `"ID & QR"` (line 94) to `"ID Card"`
- Rename the `IdQr` component to `IdCardSection` (or similar)
- Update the tab rendering: `{tab === "ID Card" && (<IdCardSection ... />)}`

### 9.2 Rework the section content

The section should show:

1. **Current live card** — status badge, card code, issue date, link to card detail
2. **Card history** — a compact list of all previous cards for this sevadar (issued, revoked, damaged, etc.) with date and reason. Use the existing `/id-cards?sevadar_id=` API or add a dedicated endpoint.
3. **Issue card button** — if no live card exists (keep existing `useIssueIdCard` hook)
4. Remove QR regenerate/revert buttons if WP8 determined they are not needed

### 9.3 Use `/impeccable` skill for all UI changes

This entire work package is frontend — load the `/impeccable` context before making changes.

**Files touched:**
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx` (use `/impeccable`)

---

## Implementation Order

No commits (local or remote) until owner has tested and validated the functionality.

1. **WP1** — Template as code constant (unblocks printing immediately)
2. **WP2** — Remove auto status transitions
3. **WP3** — Simplify status enums (includes Alembic migration)
4. **WP4** — Remove batch re-download
5. **WP5** — Enable bulk actions beyond VOID
6. **WP7** — Simplify print page and remove preflight
7. **WP6** — Add placeholder photo frontend
8. **WP8** — Remove QR HMAC digest — store raw tokens
9. **WP9** — Rename "ID & QR" tab to "ID Card" with card history

WP1 is the critical fix — it unblocks printing. WP2-WP4 are cleanup. WP5-WP7 are workflow improvements. WP8 removes digest complexity. WP9 is a UI polish step.

---

## Guardrails

- **No commits (local or remote) until the owner has tested and validated all changes**
- When committing is approved: all commits via `/caveman-commit` skill
- All UI changes via `/impeccable` skill
- No merges
- No changes outside the scope of this plan
- Tests must pass after each work package
- STE-100 Simplified Technical English in all new comments and docstrings

---

## Out of Scope

- Dropping the `id_card_template` table (future migration)
- Changes to the QR check-in flow (resolving/scanning logic unchanged beyond raw token lookup)
- Changes to the sevadar creation flow (QR auto-generation already works correctly)
- Changes to the card detail page (`/id-cards/[id]`)

---

## Acceptance Criteria

1. Printing works on a freshly migrated database with no fixture seeding — no "No approved ID-card template" error
2. Downloading a PDF or Badgy ZIP does NOT change any card's status
3. `IdCardStatus` has exactly **6 values**: DRAFT, PRINTED, ACTIVE, DAMAGED, REVOKED, RETURNED — no READY, PRINT_FAILED, DISTRIBUTION_PENDING, VOID, or REPLACED
4. No batch re-download UI or API exists
5. Bulk actions on the ID cards register support PRINTED, ACTIVE, and REVOKED transitions (not just the old VOID)
6. The `replace_id_card()` flow sets old cards to REVOKED (not the removed REPLACED status)
7. The print page shows all cards (not just DRAFT), with non-DRAFT cards shown as disabled
8. Placeholder photo selection is available in the print page frontend for operators with the `id_cards.placeholder_photo.approve` permission
9. The preflight flow from the sevadars page is removed
10. All UI references to "void" are replaced with "revoke"
11. Data migration converts existing VOID→REVOKED and REPLACED→REVOKED rows
12. All existing tests pass (with appropriate updates)
13. `digest_token()` returns the token as-is — no HMAC, no SECRET_KEY dependency in the QR path
14. Data migration overwrites HMAC digests with raw tokens from the legacy Django DB for all 2,533 legacy credentials
15. Existing QR cards continue to scan and resolve after the migration
16. Sevadar profile tab reads "ID Card" (not "ID & QR") and shows card history for that sevadar
17. QR regenerate/revert buttons removed from sevadar profile if no longer needed per owner decision
