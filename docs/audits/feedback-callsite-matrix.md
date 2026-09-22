# Feedback callsite matrix

**Audit status:** Complete inventory; migration status starts at `pending`.

**Scope:** `apps/frontend/src`.

**Inventory counts:** 52 direct `from "sonner"` import matches: 50 production files, one test file, and the toaster wrapper. Native browser confirmation/prompt calls: 19 callsites across 11 files. These counts are import/callsite counts, not a count of every individual `toast.*` invocation.

**Ownership rule:** Each production file belongs to exactly one migration commit. Tests move with their owning domain. The Sonner wrapper and feedback adapter are the only allowed Sonner imports after migration.

## Direct Sonner imports

| Owner              | File                                                                  | Current mechanism                                                                               | Target                                                       |
| ------------------ | --------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| Allocation/reports | `apps/frontend/src/app/(app)/allocation/page.tsx`                     | Success/error toasts; inline response-detail parsing                                            | `feedback` adapter + structured API errors                   |
| Attendance         | `apps/frontend/src/app/(app)/attendance-intake/page.tsx`              | Success/error toasts                                                                            | `feedback` adapter; inline validation                        |
| Attendance         | `apps/frontend/src/app/(app)/attendance/page.tsx`                     | Export and attendance success/error toasts                                                      | `feedback` adapter; structured API errors                    |
| ID cards           | `apps/frontend/src/app/(app)/id-cards/page.tsx`                       | Download/void success/error toasts                                                              | `feedback` adapter; `ConfirmDialog` for destructive actions  |
| ID cards           | `apps/frontend/src/app/(app)/id-cards/[id]/page.tsx`                  | Transition/replacement success/error; native replacement confirmation                           | `feedback` adapter + `ConfirmDialog`                         |
| ID cards           | `apps/frontend/src/app/(app)/id-cards/print/page.tsx`                 | Export success/error; local `errorDetail` helper                                                | `feedback` adapter + structured API errors                   |
| Allocation/reports | `apps/frontend/src/app/(app)/reports/allocation/page.tsx`             | Export success/error                                                                            | `feedback` adapter                                           |
| Allocation/reports | `apps/frontend/src/app/(app)/reports/attendance/page.tsx`             | Export success/error                                                                            | `feedback` adapter                                           |
| Allocation/reports | `apps/frontend/src/app/(app)/reports/certificates/page.tsx`           | Export success/error                                                                            | `feedback` adapter                                           |
| Allocation/reports | `apps/frontend/src/app/(app)/reports/induction/page.tsx`              | Export success/error                                                                            | `feedback` adapter                                           |
| Allocation/reports | `apps/frontend/src/app/(app)/reports/seva/page.tsx`                   | Export success/error                                                                            | `feedback` adapter                                           |
| Rotation           | `apps/frontend/src/app/(app)/rotation/page.tsx`                       | Delete success/error; native delete confirmation                                                | `feedback` adapter + `ConfirmDialog`                         |
| Rotation           | `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`             | Import/finalise/removal/delete success/error; three native confirmations                        | `feedback` adapter + `ConfirmDialog`                         |
| Rotation           | `apps/frontend/src/app/(app)/rotation/new/page.tsx`                   | Mutation success/error; local `errMsg` helper                                                   | `feedback` adapter + structured API errors                   |
| Attendance         | `apps/frontend/src/app/(app)/sangat-attendance/page.tsx`              | Attendance/export success/error; response-detail parsing                                        | `feedback` adapter + structured API errors                   |
| People             | `apps/frontend/src/app/(app)/sangat/page.tsx`                         | CSV success/error and selection-limit errors                                                    | `feedback` adapter                                           |
| People             | `apps/frontend/src/app/(app)/sangat/[sangatId]/page.tsx`              | Family assignment/create success/error                                                          | `feedback` adapter                                           |
| People             | `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`         | Validation/success/error toasts; `formatApiError`                                               | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/app/(app)/sangat/new/page.tsx`                     | Validation/duplicate/create success/error toasts                                                | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/centres/page.tsx`               | CRUD success/error; local `errorDetail`; native confirm/prompt                                  | `feedback` adapter + `ReasonDialog`                          |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/certificate-types/page.tsx`     | CRUD success/error; response-detail parsing                                                     | `feedback` adapter + structured API errors                   |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/check-in/page.tsx`              | CRUD success/error                                                                              | `feedback` adapter                                           |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/document-types/page.tsx`        | CRUD success/error; response-detail parsing                                                     | `feedback` adapter + structured API errors                   |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/events/page.tsx`                | CRUD success/error; local `errorDetail`; native prompt                                          | `feedback` adapter + `ReasonDialog`/edit dialog              |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/roles/page.tsx`                 | Archive success/error; inline role errors; response-detail parsing                              | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/security/page.tsx`              | MFA success/error; response-detail parsing                                                      | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx`            | CRUD success/error; legacy inline classes                                                       | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/app/(app)/settings/suburbs/page.tsx`               | CRUD success/error                                                                              | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/app/(app)/sevadars/page.tsx`                       | List actions and toasts                                                                         | `feedback` adapter                                           |
| People             | `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`           | Check-in/out, attendance, document, QR success/error; native confirmations; local detail parser | `feedback` adapter + `ConfirmDialog` + structured API errors |
| People             | `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`      | Validation/success/error toasts; `formatApiError`                                               | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/app/(app)/sevadars/new/page.tsx`                   | Registration validation/duplicate/create success/error toasts                                   | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/app/(app)/visitors/page.tsx`                       | Visit-end success/error; native confirmation; local detail parser                               | `feedback` adapter + `ConfirmDialog`                         |
| People             | `apps/frontend/src/app/(app)/waitlist/page.tsx`                       | Waitlist actions and toasts                                                                     | `feedback` adapter                                           |
| People             | `apps/frontend/src/app/(app)/waitlist/[entryId]/page.tsx`             | Remove/restore toasts; native confirmations                                                     | `feedback` adapter + `ConfirmDialog`                         |
| Attendance         | `apps/frontend/src/components/attendance/manual-attendance.tsx`       | Attendance error toast; `formatApiError`                                                        | `feedback` adapter + structured API errors                   |
| Admin/auth         | `apps/frontend/src/components/auth/mfa-challenge-host.tsx`            | MFA success/error toasts                                                                        | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/components/families/phone-tree-upload.tsx`         | Upload/remove success/error; native confirmation                                                | `feedback` adapter + `ConfirmDialog`                         |
| Rotation           | `apps/frontend/src/components/rotation/final-rotations-modal.tsx`     | Batch export success/error                                                                      | `feedback` adapter                                           |
| Rotation           | `apps/frontend/src/components/rotation/generate-modal.tsx`            | Batch operation success/error                                                                   | `feedback` adapter                                           |
| Rotation           | `apps/frontend/src/components/rotation/waitlist-intake-modal.tsx`     | Intake success/error; local `errMsg` helper                                                     | `feedback` adapter + structured API errors                   |
| Admin/auth         | `apps/frontend/src/components/settings/role-assignment-dialog.tsx`    | Inline/global errors and toasts                                                                 | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/components/settings/role-editor-dialog.tsx`        | Inline/global errors and toasts                                                                 | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/components/settings/user-account-dialog.tsx`       | Inline/global errors and toasts                                                                 | `feedback` adapter + `InlineFeedback`                        |
| Admin/auth         | `apps/frontend/src/components/settings/user-create-dialog.tsx`        | Inline/global errors and toasts                                                                 | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/components/sevadars/certificate-verify-toggle.tsx` | Certificate mutation success/error                                                              | `feedback` adapter                                           |
| People             | `apps/frontend/src/components/sevadars/finish-seva-dialog.tsx`        | Dialog mutation success/error                                                                   | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/components/sevadars/placements-section.tsx`        | Placement-end success/error; two native confirmations                                           | `feedback` adapter + `ConfirmDialog`                         |
| People             | `apps/frontend/src/components/sevadars/seva-dialog.tsx`               | Seva mutation success/error                                                                     | `feedback` adapter + `InlineFeedback`                        |
| People             | `apps/frontend/src/components/waitlist/assign-to-rotation-modal.tsx`  | Assignment success/error; local `errMsg` helper                                                 | `feedback` adapter + structured API errors                   |
| Test support       | `apps/frontend/src/app/(app)/sangat-attendance/page.test.tsx`         | Direct Sonner import/mock                                                                       | Mock `@/lib/feedback`                                        |
| Foundation         | `apps/frontend/src/components/ui/sonner.tsx`                          | Sonner presentation wrapper                                                                     | Remains allowlisted presentation import                      |

## Native confirmation and prompt calls

| Owner      | File                                                           | Operation                                     | Target                                             |
| ---------- | -------------------------------------------------------------- | --------------------------------------------- | -------------------------------------------------- |
| ID cards   | `apps/frontend/src/app/(app)/id-cards/[id]/page.tsx`           | Replace existing card                         | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/app/(app)/rotation/page.tsx`                | Delete rotation                               | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`      | Finalise remaining proposals                  | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`      | Remove allocated waitlist entries             | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`      | Delete cycle                                  | `ConfirmDialog`                                    |
| Admin/auth | `apps/frontend/src/app/(app)/settings/centres/page.tsx`        | Deactivate centre + collect reason            | `ReasonDialog`                                     |
| Admin/auth | `apps/frontend/src/app/(app)/settings/events/page.tsx`         | Rename event type                             | Existing edit dialog or controlled form; no prompt |
| People     | `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`    | Replace document                              | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`    | Remove document                               | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`    | Regenerate QR                                 | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/app/(app)/visitors/page.tsx`                | End hosted guest visit                        | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/app/(app)/waitlist/[entryId]/page.tsx`      | Remove waitlist entry                         | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/app/(app)/waitlist/[entryId]/page.tsx`      | Restore waitlist entry                        | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/components/families/phone-tree-upload.tsx`  | Remove phone-tree form                        | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/components/rotation/board.tsx`              | Remove person from rotation, row action       | `ConfirmDialog`                                    |
| Rotation   | `apps/frontend/src/components/rotation/board.tsx`              | Remove person from rotation, alternate action | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/components/sevadars/placements-section.tsx` | End placement, row action                     | `ConfirmDialog`                                    |
| People     | `apps/frontend/src/components/sevadars/placements-section.tsx` | End placement, detail action                  | `ConfirmDialog`                                    |

## Legacy inline feedback surfaces

These files must migrate before the final cleanup removes legacy classes:

- `apps/frontend/src/app/globals.css`: definitions for `.task8-error`, `.task8-form-error`, `.task8-action-error`, `.auth-error`, and the `cn-toast` hook.
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`: `.task8-form-error`.
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`: `.task8-form-error`.
- `apps/frontend/src/app/(app)/settings/seva-areas/page.tsx`: `.task8-form-error` and `.task8-action-error`.
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`: `.task8-form-error`.
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx`: `.task8-form-error`.
- `apps/frontend/src/app/change-password/page.tsx`: `.auth-error`.
- `apps/frontend/src/app/sign-in/[[...sign-in]]/page.tsx`: `.auth-error`.
- `apps/frontend/src/components/person-delete-dialog.tsx`: `.task8-error`; retain specialized deletion behaviour while using `InlineFeedback`.
- `apps/frontend/src/components/sangat/duplicate-review-dialog.tsx`: `.task8-error`.
- `apps/frontend/src/components/sevadars/sevadar-contact-fields.tsx`: `.task8-action-error`; preserve `.task8-repeatable-grid` layout.

## Ad hoc error extraction inventory

- `apps/frontend/src/app/(app)/allocation/page.tsx`: inline response-detail reads.
- `apps/frontend/src/app/(app)/id-cards/print/page.tsx`: `errorDetail`.
- `apps/frontend/src/app/(app)/rotation/new/page.tsx`: `errMsg`.
- `apps/frontend/src/app/(app)/sangat-attendance/page.tsx`: inline response-detail read.
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`: `formatApiError`.
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`: response-detail reads for duplicate/create errors.
- `apps/frontend/src/app/(app)/settings/centres/page.tsx`: `errorDetail`.
- `apps/frontend/src/app/(app)/settings/certificate-types/page.tsx`: response-detail read.
- `apps/frontend/src/app/(app)/settings/document-types/page.tsx`: response-detail read.
- `apps/frontend/src/app/(app)/settings/events/page.tsx`: `errorDetail`.
- `apps/frontend/src/app/(app)/settings/roles/page.tsx`: response-detail read.
- `apps/frontend/src/app/(app)/settings/security/page.tsx`: response-detail reads.
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`: local detail parser plus `formatApiError`.
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`: `formatApiError`.
- `apps/frontend/src/app/(app)/visitors/page.tsx`: local validation-list parser.
- `apps/frontend/src/app/change-password/page.tsx`: Axios detail handling.
- `apps/frontend/src/components/attendance/manual-attendance.tsx`: `formatApiError`.
- `apps/frontend/src/components/attendance/qr-check-in.tsx`: Axios detail handling; no Sonner import, but catalogued for inline status normalization.
- `apps/frontend/src/components/rotation/waitlist-intake-modal.tsx`: `errMsg`.
- `apps/frontend/src/components/waitlist/assign-to-rotation-modal.tsx`: `errMsg`.

## Migration status

All rows begin `pending`. A domain commit changes its rows to `migrated` only after its focused tests pass and its static callsite sweep is clean. The final cleanup requires every row to be `migrated` and the static sweep to return zero unauthorized direct Sonner imports, zero native browser dialogs, and zero legacy feedback classes.
