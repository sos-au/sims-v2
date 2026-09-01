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
