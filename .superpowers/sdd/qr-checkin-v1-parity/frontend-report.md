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
- Full suites, formatters and linters were not run, as required by the brief.
