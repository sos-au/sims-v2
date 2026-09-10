# Frontend QR parity report

## Changed files

- `apps/frontend/src/components/attendance/qr-check-in.tsx`
  - Removed the in-app camera scanner.
  - Unified deep-link and manual token resolution without rewriting the URL.
  - Added check-in, check-out, cancel, blocked, inactive, gate refusal, loading,
    error and terminal result states.
  - Rebuilt the primary content as a centred mobile-first column with token
    fallback below it.
- `apps/frontend/src/components/attendance/qr-check-in.test.tsx`
  - Added focused component coverage for deep-link resolution, check-out and
    client-only cancellation.
- `apps/frontend/src/lib/attendance-api.ts`
  - Added the typed QR check-out mutation and attendance query invalidation.
- `apps/frontend/src/lib/api.ts`
  - Set the Axios default timeout to 15 seconds.

## Commits

- `fb3ead08` — `feat(qr): restore check-in parity`

## Tests and output

- Initial focused run before production edits:
  - `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  - `3 failed`: URL replacement, missing check-out state, missing cancellation.
- Final focused component run:
  - `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  - `1 passed`, `3 tests passed`.
- Final relevant type check:
  - `npm run typecheck`
  - Passed with no TypeScript errors.

## Concerns

- Vitest prints the existing Vite CommonJS/ESM configuration warning during the
  focused component run. The tests still pass.
- Full suites and formatter were not run, as required by the brief.

## Round 2 review fix

- Replaced render-time ref synchronisation with a dependency-based stable
  resolver. The initial-token guard still prevents duplicate deep-link requests,
  while manual entry uses the current token state.
- `d6c52c8f` — `fix(qr): remove render-time resolver refs`

### Round 2 verification

- `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  — `1 passed`, `7 tests passed`.
- `npm run typecheck` — passed with no TypeScript errors.
- `npm run lint` — passed with no ESLint errors or warnings.
- Vitest still prints the existing Vite CommonJS/ESM configuration warning.

## Review fixes

- Added shared 404 mapping for check-in and check-out mutations:
  `Attendance not recorded`, `Sevadar not found`, `Please check with office`,
  and `Scan next`.
- Kept `Checkout` and `Cancel` available for an active checked-in sevadar when
  a gate only blocks a new check-in; the gate label and detail remain visible.
- Disabled and guarded `Cancel` while an attendance mutation is pending.
- Added focused regression coverage for the three fixes and extended the
  component test count from 3 to 7.
- `23a68631` — `fix(qr): close frontend parity review findings`

### Review verification

- Initial review-fix run:
  - `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  - `4 failed`: expected failures for the two 404 mappings, checked-in gate
    checkout, and pending cancel guard.
- Final review-fix run:
  - `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  - `1 passed`, `7 tests passed`.
- Final relevant type check:
  - `npm run typecheck`
  - Passed with no TypeScript errors.

## Round 3 format fix

- Ran Prettier only on the two changed QR component files.
- `968f43fd` — `style(qr): format QR parity components`

### Round 3 verification

- `npm run test:component -- --run src/components/attendance/qr-check-in.test.tsx`
  — `1 passed`, `7 tests passed`.
- `npm run typecheck` — passed with no TypeScript errors.
- `npm run lint` — passed with no ESLint errors or warnings.
- `npx prettier --check src/components/attendance/qr-check-in.test.tsx
  src/components/attendance/qr-check-in.tsx` — all matched files passed.
- Vitest still prints the existing Vite CommonJS/ESM configuration warning.
