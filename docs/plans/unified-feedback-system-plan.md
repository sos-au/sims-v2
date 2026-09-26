# Unified feedback and confirmation system

**Status:** Revised proposal; no implementation changes made.

**Goal:** Replace competing toast, inline error, native confirmation, and API-error patterns with one accessible feedback system that fits the SIMS Field Sheet design system and can be migrated incrementally.

**Branch:** `feat/unified-feedback-system`

**Repository constraints:** Follow `REPO_GOVERNANCE.md`. Commits are atomic and Conventional Commits. Preserve unrelated worktree changes. Do not commit on `main`. Every UI commit requires an `/impeccable` review before editing and browser verification after the affected surface is migrated.

---

## 1. Review findings and decisions

The supplied review is directionally correct. Repository checks confirm:

- `apps/frontend/src/components/ui/sonner.tsx` is the global Sonner wrapper, mounted once from `apps/frontend/src/app/layout.tsx`.
- The wrapper currently supplies icons and a `cn-toast` class hook, but no project duration, close-button, stack, duplicate, or layering policy.
- `apps/frontend/src/lib/api-error.ts` currently returns one string from FastAPI string or validation-list details. It has no status, retryability, action, or field-error result.
- The current direct Sonner import sweep returns **52 import matches**: 50 production callsite files, one test importing Sonner directly, and the wrapper itself. The exact callsite matrix is a required Phase 1 artifact; the previously quoted 334 toast-callsite figure must not be treated as authoritative until generated from that matrix.
- Native confirmation/prompt calls occur in **19 callsites across 11 files**.
- `FamilySearchCombobox`, `PersonDeleteDialog`, `SevaDialog`, `FinishSevaDialog`, `DuplicateReviewDialog`, and the existing `Dialog` primitives are established patterns. New work must extend those patterns rather than replace them with clean-sheet components.
- The approved tokens are `--ok` / `--ok-tint`, `--warn` / `--warn-tint`, and `--danger` / `--danger-tint`, with `--field-ink`, `--field-ink-soft`, `--field-rule`, and `--field-ring` for the Field Sheet shell. Teal remains an action/structural colour, not a generic status colour.

### Decisions incorporated from review

1. **Atomic commit plan:** Each foundation and domain migration has a Conventional Commit subject and file manifest below.
2. **Impeccable gate:** Every UI commit names an explicit `/impeccable` review and screenshot checkpoint.
3. **Existing-pattern reuse:** `Dialog` and `PersonDeleteDialog` are the confirmation reference implementations. `FamilySearchCombobox` remains the family-search reference.
4. **Success persistence corrected:** Success messages auto-dismiss after 6 seconds by default. Errors and warnings persist until dismissed or resolved. Success/info may opt into persistence only when the message represents an unresolved state or offers a necessary action.
5. **Loading toasts removed from this scope:** Existing button pending states remain. Loading-to-success/error toast lifecycles are a separate follow-up plan because the repository has no current `toast.loading()` callsites.
6. **No custom ESLint plugin in this scope:** Final verification uses a static import/dialog sweep. A CI/ESLint enforcement rule is a separate build-system proposal and must not be bundled into the feedback migration.
7. **Incremental rollout:** Migrate by domain. Each domain commit can be reverted independently while the shared adapter remains compatible with the unmigrated routes.
8. **No React provider is required:** Sonner is already a global client-side service mounted at the root. A small imperative `feedback` adapter is simpler and avoids context timing problems. A provider may be introduced later only if cross-screen feedback state becomes necessary.

---

## 2. Scope and non-goals

### In scope

- Structured API-error normalization.
- One project feedback adapter around Sonner.
- Durable, accessible toaster presentation and Field Sheet styling.
- Reusable inline feedback surface.
- Reusable destructive confirmation and required-reason dialogs.
- Incremental migration of every current direct Sonner and native-confirmation callsite.
- Consistent message copy, action/retry semantics, and duplicate handling.
- Focused tests for primitives and representative route workflows.
- Authenticated browser verification on desktop, mobile, keyboard, and reduced-motion surfaces.

### Out of scope

- New background-operation infrastructure or loading toasts.
- Changes to backend APIs, persistence, authentication architecture, or mutation semantics.
- A runtime feature flag: domain commits are the rollback boundary.
- A custom ESLint plugin or CI workflow change. Static enforcement can be proposed separately after migration proves stable.
- Rewriting specialized dialogs that already meet the contract. `PersonDeleteDialog` remains specialized; it may consume the new error normalizer but should not be flattened into a generic confirmation.

---

## 3. Feedback contract

### 3.1 Message classes

| Class        | Default placement                                                               |                                     Default lifetime | Required content                                              |
| ------------ | ------------------------------------------------------------------------------- | ---------------------------------------------------: | ------------------------------------------------------------- |
| Success      | Global toast when result is away from the source; otherwise inline/state update |                                            6 seconds | What completed; affected object where useful                  |
| Information  | Inline beside the source control whenever possible                              | Until state changes for inline; 6 seconds for global | State and next step                                           |
| Warning      | Inline or global depending on source                                            |                                           Persistent | Risk/partial result and next action                           |
| Error        | Inline for field/query/form errors; global for detached mutations               |                                           Persistent | What failed, recovery action, and retry/action when available |
| Confirmation | Themed dialog                                                                   |                               Until the user chooses | Consequence, safe cancel, explicit primary action             |

All global messages have an accessible close button. Errors and warnings never auto-dismiss. Success does not remain indefinitely merely because the mutation succeeded.

### 3.2 Message API

Create an adapter with this shape:

```ts
feedback.success({
  id: "attendance:record:entry-123",
  title: "Attendance recorded",
  description: "The entry was saved for Melbourne.",
});

feedback.error({
  id: "attendance:record:entry-123:error",
  title: "Could not record attendance",
  description: "Check the highlighted fields and try again.",
  action: { label: "Retry", onClick: retry },
});
```

The adapter owns:

- `success`, `info`, `warning`, `error`, and `dismiss` methods.
- Stable optional IDs. Reusing an explicit ID updates the existing message; identical text without an ID is not globally deduplicated because repeated legitimate actions must remain observable.
- Default durations: success/info 6,000 ms; warning/error `Infinity`.
- Explicit per-message overrides for persistent success/info and deliberate transient warnings.
- Status icons and semantic text; no colour-only status.
- Safe action callbacks and retry labels.
- `errorFrom(error, context)` using the structured API-error result.
- No raw technical exceptions, status codes, or backend field identifiers in rendered copy.

### 3.3 Migration policy

- Validation errors stay next to the invalid field or form. A global summary is allowed only when the source is not visible.
- Query-load failures use `InlineFeedback` with a retry action and remain visible until the query succeeds.
- Detached row/table mutations use a persistent global error with retry where safe.
- Do not emit both a global error toast and an identical inline error for one failure.
- Mutation buttons retain their existing `isPending` disabled/loading state. No route adds a loading toast in this plan.
- Every migrated mutation explicitly defines success copy, failure copy, pending source state, and whether confirmation is required.

---

## 4. Foundation design

### 4.1 Structured API errors

Extend `apps/frontend/src/lib/api-error.ts` with:

```ts
export type UserFeedbackError = {
  title: string;
  description: string;
  fieldErrors?: Record<string, string>;
  status?: number;
  retryable: boolean;
  action?: "retry" | "sign-in" | "request-access" | "refresh";
};
```

`normalizeApiError(error, context)` must handle:

- FastAPI string details.
- FastAPI/Pydantic validation arrays.
- Field locations converted to readable labels.
- 401 session expiry (`sign-in`).
- 403 permission failures (`request-access`).
- 404 missing records (`refresh` where appropriate).
- 409 conflicts/already-processed records.
- 422 validation details with `fieldErrors`.
- Network/offline failures (`retry`).
- 5xx failures (`retry`).
- Unknown errors using the caller fallback.

The existing `formatApiError` becomes a temporary compatibility implementation backed by the structured normalizer. It is deleted in the final cleanup commit after all callers migrate.

### 4.2 Feedback adapter and toaster

Add `apps/frontend/src/lib/feedback.ts` as the only imperative application import of Sonner's `toast` API. Keep `apps/frontend/src/components/ui/sonner.tsx` as the presentation wrapper and the only other permitted Sonner import.

Update the wrapper and `apps/frontend/src/app/globals.css` to provide:

- Explicit durations and `closeButton` support.
- `visibleToasts` cap of four; use Sonner's supported stack/expansion behaviour rather than inventing a second notification system.
- Stable action button treatment using existing button primitives/tokens.
- `--ok`, `--ok-tint`, `--warn`, `--warn-tint`, `--danger`, `--danger-tint`, `--field-ink`, and `--field-ink-soft` only.
- Cool border-first surfaces; no gradients, glass, decorative stripes, or teal status backgrounds.
- `z-index` below the existing dialog layer (`z-50`) so dialogs are never obscured by notifications.
- Desktop placement that does not cover the topbar; mobile placement with `env(safe-area-inset-bottom)` handling.
- `prefers-reduced-motion` support and no focus stealing for ordinary success/info messages.
- Screen-reader announcements without duplicate icon-only announcements.

The root `Toaster` mount in `app/layout.tsx` remains the single mount; no second provider or toaster is introduced.

### 4.3 Inline feedback

Add `apps/frontend/src/components/feedback/inline-feedback.tsx` with `info`, `success`, `warning`, and `error` variants.

Props include title, description, optional action, optional dismiss callback, and optional field-error summary. The component must:

- Pair the status token with a Lucide icon and readable text.
- Use `role="alert"` for warning/error and `role="status"` for info/success.
- Use `aria-live="assertive"` for errors/warnings and `aria-live="polite"` for info/success.
- Use approved tinted surfaces without a decorative colour stripe.
- Preserve visible focus rings and keyboard action/dismiss controls.

It replaces `.task8-form-error`, `.task8-action-error`, `.auth-error`, and equivalent ad hoc status blocks only after each owning route is migrated.

### 4.4 Confirmation and reason dialogs

Add `apps/frontend/src/components/feedback/confirm-dialog.tsx` and `reason-dialog.tsx`, built on `components/ui/dialog.tsx` and following `PersonDeleteDialog`'s reset-key, pending, inline-error, and retry patterns.

Required behaviour:

- Controlled `open`/`onOpenChange`.
- Consequence text and explicit labels such as `Remove document`, `End visit`, or `Regenerate QR code`.
- Safest-action initial focus, Escape-to-cancel, Enter-key support, and focus trapping from the existing dialog primitive.
- Destructive action uses `.btn-danger` and `--danger`/`--danger-tint`.
- `onConfirm` may be async; the dialog remains open while pending and cannot be dismissed accidentally.
- Mutation errors remain inside the dialog with retry; no duplicate global toast.
- Required reason input validates before submission and exposes the error as `role="alert"`.

Existing specialized dialogs stay specialized and may adopt `normalizeApiError`/`InlineFeedback` internally.

---

## 5. Phase 1 — audit and contract matrix

Before changing route code, generate `docs/audits/feedback-callsite-matrix.md` from repository searches. Each row must contain:

- Domain and exact file path.
- Symbol/handler.
- Current mechanism: Sonner success/info/warning/error, inline message, query error, native confirmation/prompt, or mixed.
- Inline extraction helpers such as `errMsg`, `errorDetail`, and equivalent per-screen response parsing must be catalogued separately and replaced by the structured normalizer.
- Target primitive and message class.
- Success copy, failure copy, pending source state, retry/action, and confirmation requirement.
- Existing test file and new/updated test requirement.

The matrix is the source of truth for migration completeness. It must include the 52 Sonner import matches and all 19 native confirmation/prompt callsites, then count actual `toast.*` calls separately from import files.

**Commit 1 — `docs: inventory feedback callsites`**

Files:

- `docs/audits/feedback-callsite-matrix.md` — new generated/manual-reviewed matrix.

Acceptance:

- No route is assigned to two migration commits.
- Every native confirmation/prompt has a target dialog and reason requirement recorded.
- Every mutation row names success, failure, and pending behaviour.

No UI edits occur in this commit.

---

## 6. Phase 2 — foundation commits

Every UI foundation commit requires `/impeccable` review against `.impeccable/design.json`, then focused tests and browser screenshots of the changed surface.

### Commit 2 — `feat: normalize frontend API feedback errors`

Files:

- `apps/frontend/src/lib/api-error.ts`
- `apps/frontend/src/lib/api-error.test.ts` — new.

Acceptance:

- Structured results cover string detail, validation arrays, fields, 401, 403, 404, 409, 422, network, 5xx, and unknown errors.
- Raw exception objects and HTTP jargon never appear in the returned user copy.
- Existing `formatApiError` callers retain behaviour until their domain migration.

### Commit 3 — `feat: add durable feedback adapter`

Files:

- `apps/frontend/src/lib/feedback.ts` — new.
- `apps/frontend/src/lib/feedback.test.ts` — new.
- `apps/frontend/src/components/ui/sonner.tsx`.
- `apps/frontend/src/components/ui/sonner.test.tsx` — new.
- `apps/frontend/src/app/globals.css`.

Acceptance:

- Success/info default to 6 seconds; warning/error default to `Infinity`.
- Close buttons, action buttons, stable IDs, and explicit dismiss work by keyboard.
- Duplicate IDs update rather than stack duplicate messages.
- Toast layer is below dialogs and usable on desktop/mobile.
- Existing direct route imports remain untouched until their migration commit.

### Commit 4 — `feat: add inline feedback primitive`

Files:

- `apps/frontend/src/components/feedback/inline-feedback.tsx` — new.
- `apps/frontend/src/components/feedback/inline-feedback.test.tsx` — new.
- `apps/frontend/src/app/globals.css`.

Acceptance:

- All four variants expose the correct role/live region, icon, text contrast, focus state, action, and dismiss behaviour.
- No vertical decorative status stripe is introduced.

### Commit 5 — `feat: add confirmation feedback dialogs`

Files:

- `apps/frontend/src/components/feedback/confirm-dialog.tsx` — new.
- `apps/frontend/src/components/feedback/confirm-dialog.test.tsx` — new.
- `apps/frontend/src/components/feedback/reason-dialog.tsx` — new.
- `apps/frontend/src/components/feedback/reason-dialog.test.tsx` — new.
- `apps/frontend/src/app/globals.css`.

Acceptance:

- Confirm, cancel, Escape, Enter, focus trapping, pending lockout, destructive styling, required reason, inline failure, and retry are tested.
- `PersonDeleteDialog` remains passing and is used as the behavioural reference.

---

## 7. Phase 3 — incremental route migration

Each commit below must update the exact files in its manifest, update existing route/component tests in the same domain, and update the audit matrix row status. A domain commit is complete only when its files contain no direct `sonner` toast import and no native confirmation call.

### Commit 6 — `refactor: migrate people feedback`

Production files:

- `apps/frontend/src/app/(app)/sevadars/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx`
- `apps/frontend/src/app/(app)/sangat/page.tsx`
- `apps/frontend/src/app/(app)/sangat/[sangatId]/page.tsx`
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`
- `apps/frontend/src/app/(app)/visitors/page.tsx`
- `apps/frontend/src/app/(app)/waitlist/page.tsx`
- `apps/frontend/src/app/(app)/waitlist/[entryId]/page.tsx`
- `apps/frontend/src/components/families/phone-tree-upload.tsx`
- `apps/frontend/src/components/waitlist/assign-to-rotation-modal.tsx`
- `apps/frontend/src/components/sevadars/certificate-verify-toggle.tsx`
- `apps/frontend/src/components/sevadars/finish-seva-dialog.tsx`
- `apps/frontend/src/components/sevadars/placements-section.tsx`
- `apps/frontend/src/components/sevadars/sevadar-contact-fields.tsx`
- `apps/frontend/src/components/sevadars/seva-dialog.tsx`

Tests to update/add alongside this commit:

- Existing tests for the listed routes/components.
- `apps/frontend/src/components/families/phone-tree-upload.test.tsx`
- `apps/frontend/src/components/sevadars/placements-section.test.tsx`
- `apps/frontend/src/components/waitlist/assign-to-rotation-modal.test.tsx` — new or migrated from the owning route test.
- Existing `apps/frontend/src/components/sevadars/sevadar-contact-fields.test.tsx` must assert the migrated inline feedback surface while preserving the repeatable-grid layout.
- `apps/frontend/src/components/sevadars/finish-seva-dialog.test.tsx`
- `apps/frontend/src/components/sevadars/seva-dialog.test.tsx`

Native dialogs covered: document replace/remove, QR regeneration, hosted guest visit ending, waitlist remove/restore, phone-tree removal, and placement ending.

### Commit 7 — `refactor: migrate attendance feedback`

Production files:

- `apps/frontend/src/app/(app)/attendance/page.tsx`
- `apps/frontend/src/app/(app)/attendance-intake/page.tsx`
- `apps/frontend/src/app/(app)/sangat-attendance/page.tsx`
- `apps/frontend/src/components/attendance/manual-attendance.tsx`

Tests:

- Existing attendance, intake, manual-attendance, and sangat-attendance tests; QR tests remain unchanged because the component has no feedback callsite.
- `apps/frontend/src/app/(app)/sangat-attendance/page.test.tsx` must mock `@/lib/feedback`, not `sonner`.

Acceptance: validation remains inline where the form is visible; check-in conflicts remain persistent and actionable; export errors use the structured normalizer.

### Commit 8 — `refactor: migrate ID card feedback`

Production files:

- `apps/frontend/src/app/(app)/id-cards/page.tsx`
- `apps/frontend/src/app/(app)/id-cards/[id]/page.tsx`
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx`

Tests:

- Existing ID-card list/detail/print tests, plus confirmation coverage for replacement.

Acceptance: replacement uses `ConfirmDialog`; CSV/Badgy/PDF actions expose persistent failures and safe retry; partial download copy identifies skipped records.

### Commit 9 — `refactor: migrate allocation and report feedback`

Production files:

- `apps/frontend/src/app/(app)/allocation/page.tsx`
- `apps/frontend/src/app/(app)/reports/allocation/page.tsx`
- `apps/frontend/src/app/(app)/reports/attendance/page.tsx`
- `apps/frontend/src/app/(app)/reports/certificates/page.tsx`
- `apps/frontend/src/app/(app)/reports/induction/page.tsx`
- `apps/frontend/src/app/(app)/reports/seva/page.tsx`

Tests:

- Existing allocation/report tests.
- Representative save, delete, export-permission, and MFA failure cases.

Acceptance: exports use one structured permission/MFA error policy; allocation mutations identify the affected demand; delete confirmation is themed.

### Commit 10 — `refactor: migrate rotation feedback`

Production files:

- `apps/frontend/src/app/(app)/rotation/page.tsx`
- `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`
- `apps/frontend/src/app/(app)/rotation/new/page.tsx`
- `apps/frontend/src/components/rotation/board.tsx`
- `apps/frontend/src/components/rotation/final-rotations-modal.tsx`
- `apps/frontend/src/components/rotation/generate-modal.tsx`
- `apps/frontend/src/components/rotation/waitlist-intake-modal.tsx`

Tests:

- Existing rotation page, board, modal, and import/export tests.
- New destructive confirmation coverage for cycle deletion, finalisation, proposal removal, and board removal.

Acceptance: every irreversible rotation action uses explicit consequence text and remains open while mutation is pending; import partial results use warning feedback.

### Commit 11 — `refactor: migrate administration and authentication feedback`

Production files:

- `apps/frontend/src/app/(app)/settings/centres/page.tsx`
- `apps/frontend/src/app/(app)/settings/certificate-types/page.tsx`
- `apps/frontend/src/app/(app)/settings/check-in/page.tsx`
- `apps/frontend/src/app/(app)/settings/document-types/page.tsx`
- `apps/frontend/src/app/(app)/settings/events/page.tsx`
- `apps/frontend/src/app/(app)/settings/roles/page.tsx`
- `apps/frontend/src/app/(app)/settings/security/page.tsx`
- `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx`
- `apps/frontend/src/app/(app)/settings/suburbs/page.tsx`
- `apps/frontend/src/app/change-password/page.tsx`
- `apps/frontend/src/app/sign-in/[[...sign-in]]/page.tsx`
- `apps/frontend/src/components/auth/mfa-challenge-host.tsx`
- `apps/frontend/src/components/settings/role-assignment-dialog.tsx`
- `apps/frontend/src/components/settings/role-editor-dialog.tsx`
- `apps/frontend/src/components/settings/user-account-dialog.tsx`
- `apps/frontend/src/components/settings/user-create-dialog.tsx`

Tests:

- Existing settings/auth/dialog tests.
- Centre deactivation required-reason flow and event-type edit flow must use `ReasonDialog`, not prompt.
- Session-expiry, permission, MFA, and load-retry cases must assert structured feedback.

---

## 8. Phase 4 — cleanup and content pass

### Commit 12 — `refactor: remove legacy feedback surfaces`

Files:

- `apps/frontend/src/lib/api-error.ts` — remove compatibility-only `formatApiError` after the matrix has no callers.
- `apps/frontend/src/app/globals.css` — remove `.task8-form-error`, `.task8-action-error`, `.auth-error`, and unused `cn-toast` hooks only after the static sweep proves no references remain.
- Any domain test files still mocking `sonner` directly, as identified by the matrix.

Acceptance:

- No direct `toast` import remains outside `apps/frontend/src/lib/feedback.ts`.
- `components/ui/sonner.tsx` remains the only permitted Sonner presentation import.
- No `window.confirm`, `confirm`, `window.prompt`, `prompt`, or `window.alert` remains in frontend source.
- No old feedback class remains referenced.
- No duplicate global-plus-inline message exists for the same failure.

No custom ESLint rule is added here. A future enforcement change may add a checked script/ESLint rule after this clean sweep and must update CI/build files atomically.

---

## 9. Verification strategy

### Foundation tests

- API error normalization for every status/detail shape in Section 4.1.
- Feedback duration, persistence, stable ID update, action, close, and dismiss behaviour.
- Inline feedback role/live-region/icon/action/dismiss behaviour.
- Confirmation and reason dialog focus, Escape, Enter, pending lockout, required reason, mutation error, and retry behaviour.

### Representative route tests

Each migration domain must retain at least:

- One form save success/failure.
- One destructive confirmation.
- One export or import flow.
- One query-load failure with retry.
- One permission/session failure.
- One validation failure.

Tests assert consumer-visible behaviour, not implementation details or Sonner internals. Existing tests that only assert exact direct Sonner calls should be migrated to assert the adapter contract or rendered feedback.

### Static checks

At the end of Phase 4, run searches over `apps/frontend/src` for:

- Direct `sonner` toast imports outside the two allowlisted adapter files.
- Native confirmation/prompt/alert calls.
- Legacy feedback classes.
- `isError` branches that render no retry or persistent inline state.
- Mutation handlers lacking explicit success/error policy in the audit matrix.

### Full repository gate

Run after the final migration commit, not per route in place of focused checks:

- Frontend contract check.
- Frontend ESLint.
- Frontend TypeScript.
- Full frontend unit and component tests.
- Frontend Prettier check.
- Frontend production build.
- Repository docs/schema validation required by CI.

Backend checks are not required for this frontend-only change unless a route/API contract is modified.

### Browser verification

Using `/impeccable` review workflow and an authenticated browser session:

1. Desktop: trigger success, persistent warning, validation error, API error with retry, and destructive confirmation.
2. Mobile viewport: repeat the same states with safe-area inset and no horizontal overflow.
3. Scroll through a dense table/form and confirm feedback does not cover topbar, primary action, table headers, or dialog controls.
4. Verify keyboard-only close, retry, cancel, confirm, reason entry, and Escape behaviour.
5. Verify screen-reader roles/names and no focus stealing for ordinary success.
6. Enable reduced motion and verify no required state depends on animation.
7. Capture screenshots for toaster stack, inline error, and confirmation dialog and review them against `.impeccable/design.json`.

If authenticated browser access is unavailable, record that as an explicit verification blocker; do not claim visual verification from component tests alone.

---

## 10. Definition of done

- The audit matrix accounts for every current direct Sonner and native-dialog callsite.
- All migrated success/info/warning/error messages use the adapter or `InlineFeedback` with the contract above.
- Success defaults to six-second dismissal; warnings/errors remain until dismissed or resolved.
- Every destructive native browser dialog is replaced by `ConfirmDialog` or `ReasonDialog`.
- Existing specialized dialogs remain accessible and use structured errors.
- Every query-load error has persistent inline feedback and retry where retry is meaningful.
- Every migrated mutation has explicit pending, success, failure, and confirmation policy.
- All API errors are normalized into user-readable structured feedback.
- No direct Sonner route imports, native browser dialogs, or legacy feedback classes remain.
- Foundation, representative route, static, full frontend, and authenticated browser checks pass.
- The work is split into atomic Conventional Commits with no unrelated files staged.

---

## 11. Separate follow-up plans

Do not expand this migration to include either item:

1. **Background operation feedback:** loading toasts, stable operation IDs, progress, partial completion, and loading-to-success/error transitions for imports, exports, card batches, and other long-running jobs.
2. **Static enforcement:** a checked import-boundary script or ESLint rule rejecting direct Sonner imports, native dialogs, and unclassified mutation feedback, with the required CI/build-system alignment.
