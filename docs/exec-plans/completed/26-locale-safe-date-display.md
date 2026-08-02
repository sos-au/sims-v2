# Locale-safe date display

Status: Completed
Owner: Lead developer
Approvers: Product, QA
Date: 2026-08-02
Authority/spec: [Spec 00](../../product-specs/00-platform-foundation.md), [Spec 10](../../product-specs/10-reports-exports.md), [Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md)
Scope label: reliability
Approval evidence: User-requested v2 date-format correction on 2026-08-02; scope
limited to frontend presentation and reviewed against accepted time/export
contracts. Independent final diff review returned no findings.
Supersedes:
Superseded by:
Feature branch: fix/au-date-format

## Purpose

Remove browser-locale-dependent date display from the React application. Use one
Australian English display contract for date-only values, instants and times while
preserving ISO values at API and export boundaries.

## Progress

- [x] Baseline/reproduction captured: direct browser-locale date calls and raw ISO
  display paths identified; focused test blocked by absent `node_modules`.
- [x] Spec approved.
- [x] Package 1 complete: shared formatter, timezone conversion and unit tests.
- [x] Package 2 complete: affected frontend display, input and export fallback paths
  migrated.
- [x] Independent QA complete: final review returned no findings.
- [x] Rerun complete: final frontend checks passed on feature worktree.
- [x] Handoff complete: completed plan and feature branch evidence ready.

## Discoveries

Record only discoveries that change scope, design, evidence or risk.

- Existing page-local formatters covered most screens but missed Activity Log,
  raw ISO fields, dashboard copy and export filename fallbacks.
- Some API datetimes are offsetless UTC strings; the shared parser normalises them
  as UTC before applying centre timezone display.
- Date-only values and centre-local form dates require separate handling from UTC
  instants; date-only parsing now uses UTC calendar components.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-02 | Keep ISO date and datetime values unchanged at API/export boundaries. | Display formatting must not corrupt authoritative data or CSV interoperability. | Change only frontend presentation paths. |
| 2026-08-02 | Use `en-AU` with text month for human-readable dates. | `02 Aug 2026` is unambiguous without relying on reader locale knowledge. | Shared formatter replaces page-local `Intl` calls. |
| 2026-08-02 | Do not change server PDF generation or XLSX builders here. | Canonical server artefacts have separate provenance and retention contracts. | Follow-up remains with Plans 08 and 10. |

## Non-goals

- Changing persisted date or datetime representations.
- Replacing client PDF generation with server rendering.
- Adding locale selection or translating the application.
- Changing number separators that are not date output.
- Moving or editing work owned by Plans 12 or 15.

## Context and Contracts

- Date-only API values use ISO `YYYY-MM-DD` and must not be parsed through the
  browser's local timezone.
- Instants remain ISO datetime values and use the fixed `en-AU` locale for display.
- API and export values remain ISO so filters, CSV consumers and Excel imports do
  not receive presentation strings.

## Ordered Packages

### Package 1: formatter contract

Prerequisite: baseline captured. Allowed files: `apps/frontend/src/lib/utils.ts`,
`apps/frontend/src/lib/utils.test.ts`. No-touch: backend, generated contracts and
active plans owned by other work. First failing command: formatter unit assertions
for date-only, datetime and time output. Implementation: add shared formatters with
fixed locale and date-only UTC parsing. Verification: focused Vitest run passes.
Recovery: remove package changes; no data migration. Handoff: Package 2 imports
only exported formatter functions.

### Package 2: display migration

Prerequisite: Package 1 green. Allowed files: affected frontend pages only.
No-touch: exports, API contracts, backend and Plans 12/15. First failing command:
repository search must find no direct date `toLocale*` calls outside the utility.
Implementation: replace duplicate formatters and raw human-readable ISO values.
Verification: lint, typecheck, format check, unit/component tests and production
build pass. Recovery: revert presentation-only changes; API data remains unchanged.

## Concrete Steps

1. Capture current locale-dependent paths and focused test baseline.
2. Approve this plan on the feature branch before implementation.
3. Add shared date-only, date-time and time formatters with unit coverage.
4. Migrate every affected frontend display path and remove duplicate formatters.
5. Run focused and broader frontend checks, then independent diff review.
6. Record evidence, move this plan to `completed/`, commit once, and complete the
   approved feature-branch lifecycle.

## Validation

- Focused: `apps/frontend`, `npm run test:unit -- src/lib/utils.test.ts`; formatter
  assertions pass under the test environment.
- Broader: `apps/frontend`, `npm run lint`, `npm run typecheck`, `npm run format`,
  `npm run test`, `npm run build`; all pass.
- Browser/visual: not run; route generation passed in production build. Manual
  browser evidence remains a residual QA follow-up.
- Independent QA: immutable merge target, diff review, and all required frontend
  checks recorded in final evidence.

## Recovery

Presentation-only changes are idempotent and have no schema or data migration.
Rollback is a normal revert of the feature commit. API and export contracts stay
unchanged throughout.

## Artefacts and Interfaces

- `formatDisplayDate` formats date-only values as `02 Aug 2026`.
- `formatDisplayDateLong` formats PDF/profile date labels with a text month.
- `formatDisplayDateTime` formats instants with fixed `en-AU` date order.
- `formatDisplayTime` formats time labels with fixed `en-AU` conventions.

## Final Evidence

- Delivered shared `en-AU` date, date-time and time formatters with strict ISO
  date-only validation, offsetless UTC normalisation, centre timezone conversion,
  and bounded local-date-to-UTC expiry conversion.
- Migrated date-bearing frontend displays, activity values, date inputs, centre
  date ranges, date-only tenure calculations, and cycle-aware export filename
  fallbacks.
- Passed in `apps/frontend`: `TZ=America/Los_Angeles npm run test:unit --
  src/lib/utils.test.ts`, `npm run test`, `npm run lint`, `npm run typecheck`,
  `npm run format`, and `npm run build`.
- Hosted/frontend coverage correction passed locally: unit coverage owns shared
  utility coverage; component coverage excludes that shared utility and passes
  existing thresholds.
- Residual risk: interactive browser visual evidence was not run. Server PDF
  canonicalisation and XLSX builder provenance remain owned by Plans 08 and 10.
