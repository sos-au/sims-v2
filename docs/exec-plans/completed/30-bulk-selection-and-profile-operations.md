# Bulk Selection and Profile Operations

Status: Completed
Owner: Lead developer
Approvers: Product, Centre Operations, Seva Management, Security, Privacy, QA
Date: 2026-08-18
Authority/spec: [Spec 03](../../product-specs/03-community-members-families.md),
[Spec 04](../../product-specs/04-sevadar-lifecycle.md),
[Spec 05](../../product-specs/05-documents-certificates-id-cards.md),
[Spec 08](../../product-specs/08-waitlist.md),
[Spec 10](../../product-specs/10-reports-exports.md),
[Spec 12](../../product-specs/12-audit-history.md),
[Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 021](../../decisions/021-id-card-batch-and-distribution-lifecycle.md)
Scope label: enhancement/security/operations
Approval evidence: User approved Plan 30 for implementation on 2026-08-18,
including bounded selected exports, profile archive output and server-revalidated
ID-card preflight. General bulk mutations remain deferred.
Completion evidence: selected exports, profile archive, card preflight and list
selection UI shipped and passed current feature-branch full validation.
Supersedes:
Superseded by:
Feature branch:

## Purpose

Reduce repeated per-record navigation for centre operators who need to act on
several sangat or sevadar records. The first release should provide bounded,
read-oriented actions and a controlled handoff into the existing ID-card batch
workspace. It must not create a second source of truth in React state or duplicate
the ID-card lifecycle owned by Plan 08 and Decision 021.

The plan addresses a real workflow gap. `/id-cards/print` and `/waitlist` already
prove that selected-row workflows are useful, but `/sangat` and `/sevadars` have no
general selection model. Existing CSV exports are filter-wide, not selection-wide,
and the profile PDF endpoint accepts one sevadar at a time.

This plan is Completed. Implementation is limited to approved read-oriented actions
and server-revalidated ID-card preflight. A new approved decision is required before
bulk mutations are added.

## Progress

- [x] Product action matrix and limits approved.
- [x] Existing authority/spec coverage confirmed; new decision raised if required.
- [x] Baseline/reproduction captured in disposable fixtures.
- [x] Package 1 shared selection complete.
- [x] Package 2 read/export operations complete.
- [x] Package 3 server-revalidated ID-card preflight handoff complete.
- [x] Independent QA complete.
- [x] Rerun complete.
- [x] Handoff complete.

Update each checkpoint. Leave unchecked until evidence exists.

## Discoveries

- `/sangat` and `/sevadars` have no multi-row selection controls. Their existing
  CSV actions export rows matching filters, not an explicit selected set.
- `/waitlist` already has `Set`-based selection, select-all-on-page and bulk caller
  assignment. It is a domain-specific precedent, not a shared bulk-action service.
- `/id-cards` already supports selected-card bulk void. `/id-cards/print` supports
  selected sevadar IDs, page selection, a bounded 500-card request and persisted
  batch history for Paper and Badgy output.
- The current ID-card baseline is incomplete against Decision 021. Immutable output
  revisions, print attempts, distribution manifests, preflight and reconciliation
  are specified but not all implemented. Plan 30 must consume those contracts and
  must not recreate their tables or silently claim the lifecycle is complete.
- `GET /api/v1/sevadars/{id}/profile/export` is a protected, TOTP-assured,
  transient PDF export with checksum and audit evidence. No multi-profile PDF or
  archive endpoint exists.
- Spec 10 already defines bounded, centre-scoped exports and output provenance.
  Selected exports must revalidate explicit IDs on the server; a client-side
  selection set is only a derived request view.
- Plan 09b explicitly defers named-document and certificate bulk ZIP export.
  Plan 30 does not reopen that deferral. Profile PDF and list CSV outputs are a
  separate question and require their own privacy review.
- Spec 04's no-partial-success rule applies to sevadar retirement with current or
  scheduled assignments. It is not a blanket rule for every read-only export.
  Export exclusions may be reported per item; state-changing operations require
  their own atomic contract.
- PAR-021 is bulk data import, not selected-record operations. It is unrelated to
  this plan except for shared bounds, review and rollback discipline.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-18 | Use Plan 30 for cross-list bulk selection and profile/card operations. | Plan 09b owns named documents and certificate evidence; Plan 08 owns the card batch baseline. | Plan 30 owns the shared operator workflow and read/export extensions without taking either domain's schema. |
| 2026-08-18 | Ship read-oriented actions before general mutations. | CSV/PDF generation is lower risk than status, assignment, document or deletion changes. | Initial approval can cover selection, exports and card-batch handoff; mutations need a later authority gate. |
| 2026-08-18 | Use explicit server-validated IDs with a bounded request size. | Frontend state must not be authoritative and filter changes must not silently change a critical operation. | Every operation rechecks centre scope, record status, permission, limits and current revision before work. |

## Approval Questions

1. Initial action set: selected Sangat CSV, selected Sevadar CSV, Sevadar profile
   PDF archive, and handoff of selected active sevadars to ID-card preflight?
2. Selection scope: current page only, or a server-side `select all matching`
   operation with an explicit maximum? Proposed first limit: 500 records.
3. Profile output: one merged PDF, one ZIP of individual PDFs, or both? Proposed
   default: ZIP plus a manifest so one malformed profile does not corrupt an
   otherwise readable merged document.
4. Output retention: approve the `TRANSIENT` stream TTL, or approve persisted
   `RECORD` retention class/TTL/legal-hold behaviour before Package 2.
5. Export permissions: reuse `sangat.export`, `sevadar.export` and
   `sevadar.profile.export`, or introduce separate bulk permissions? TOTP remains
   required for sensitive exports unless Security approves a narrower policy.
6. Privacy fields: confirm which contact, address, certificate and assignment
   fields may enter a selected export. Do not copy full profile payloads by default.
7. Mutations: defer status, retirement, assignment, document, card and delete
   actions into a separate decision/package, or approve a named subset now?
8. Document/certificate ZIP: confirm Plan 09b deferral remains unchanged.

## Non-goals

- Filtered or selected document/certificate ZIP export deferred by Plan 09b.
- General bulk delete, status change, retirement, assignment, document replacement
  or document deletion in the first release.
- Rebuilding `/waitlist` caller assignment or rotation assignment.
- Rebuilding `/id-cards` void, Paper Print or Badgy generation.
- Replacing Decision 021 batch, output, print-result or distribution models.
- Unbounded `select all`, hidden background jobs or frontend-only export authority.
- Family/household mutation workflows or merge operations.
- PAR-021 bulk migration/import and recurring contact audience exports.

## Context and Contracts

- Consume centre selection and authorisation from Plan 01/Decision 017. Every
  selected ID must be checked against requested centre scope and effective access.
- Consume member/sevadar identity and family relationships from Specs 03 and 04.
  Do not infer identity from names or phone numbers.
- Consume Spec 10 export permissions, field shaping, bounded output, TOTP and
  provenance patterns. Selected exports record actor, effective centre scope,
  selection count, source revision/hash, approved output classification, checksum
  and UTC generation time. No stream or persisted output is allowed before its
  `stream_ttl` or `retention_ttl` policy is approved.
- Consume Spec 12 and Plan 10 audit writer interfaces. Export success, denial,
  exclusion and cleanup outcomes need redacted audit evidence.
- Consume the existing sevadar profile PDF renderer and profile export field
  contract. Do not duplicate PDF layout or weaken its Latin-character, TOTP or
  centre-scope checks.
- Consume Decision 021 and Plan 08 card-batch APIs when the handoff package is
  approved. Plan 30 owns the selection snapshot and invokes Plan 08's preflight
  contract. Plan 08 owns preflight and any batch creation and returns the batch
  identifier; Plan 30 must not pass a critical selection only through a URL or
  React state.
- All new mutation routes, if later approved, use Pydantic request models,
  operation keys, revision checks, centre checks and explicit transaction rules.

## Ordered Packages

### Package 1: Shared Selection and Action Contract

Prerequisite: Product approves the action matrix, selected-field policy, maximum
size and page/filter behaviour. No migration is expected.

Allowed paths, subject to final first-red confirmation:

- `apps/frontend/src/app/(app)/sangat/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/page.tsx`
- `apps/frontend/src/components/` for a shared selection/action bar
- focused frontend tests for both list surfaces
- `packages/api-contracts/` only if a typed action contract is introduced

No-touch: member/sevadar identity tables, card batch tables, document tables,
waitlist assignment services and mutation routes.

Bounded behaviour:

- Select individual rows and all rows on the visible page.
- Show selected count and action availability by permission and record type.
- Clear or reconcile selection when centre, search, status or page context changes.
- Display excluded or no-longer-eligible IDs before an operation is submitted.
- Enforce an explicit client limit for usability, but treat the server limit as
  authoritative.
- Keep selection as a derived view only; every action submits IDs and context to a
  server contract that revalidates them.

First red: frontend component/browser tests fail selection, filter reset, page
selection, permission hiding, centre change and limit cases.

Verification: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`
and desktop/mobile browser tests for `/sangat` and `/sevadars`.

Handoff: stable selection semantics, accessibility labels, action permission matrix
and a bounded request contract for Package 2.

### Package 2: Selected Read and Export Operations

Prerequisite: Package 1 and approved field/output policy. No document/certificate
ZIP work enters this package.

Proposed interfaces:

- `POST /api/v1/sangat/bulk/export` for selected, field-shaped Sangat CSV.
- `POST /api/v1/sevadars/bulk/export` for selected, field-shaped Sevadar CSV.
- `POST /api/v1/sevadars/bulk/profile-export` for a bounded profile PDF archive,
  subject to the output-format decision.

Every request contains a centre ID and bounded explicit IDs. Backend revalidates
centre ownership, soft deletion, permissions, selection count, field policy and
current source revision. Responses are bounded downloads with checksum, approved
output classification, UTC provenance and a manifest of included/excluded IDs. The
first-release proposal is `TRANSIENT` stream output with an approved `stream_ttl`
and no persisted file; `RECORD` output requires an approved `retention_ttl`,
retention class, legal-hold handling and cleanup policy. Exclusion reasons must not
leak records outside the requester's scope.

Profile archive generation reuses the existing profile input builder and renderer.
It must not read each profile through a client loop, make N browser requests, or
leave partial temporary files. Archive creation needs bounded bytes, deterministic
entry names, cleanup on failure and an audit event for the operation.

First red: `uv run --env-file .env.test pytest
app/tests/test_bulk_profile_exports.py app/tests/test_bulk_export_authz.py -q`
must fail before implementation for empty selection, duplicate IDs, over-limit
selection, cross-centre IDs, soft-deleted records, denied permissions, TOTP denial,
field shaping, checksum, partial exclusion and cleanup cases.

Verification: focused backend tests, OpenAPI generation/contract check, full backend
quality gates, frontend API/client tests and browser export journeys.

Handoff: output schemas, exact field manifests, permission/audit matrix, archive
retention policy and evidence digests.

### Package 3: ID-Card Batch Handoff

Prerequisite: Package 1, Product approval of the handoff, and a usable Plan 08 /
Decision 021 preflight and batch-creation contract. If that dependency is not ready,
this package remains blocked; do not duplicate its incomplete lifecycle here.

Add an explicit action from selected active sevadars to the ID-card batch workspace.
Plan 30 snapshots the selection and invokes Plan 08 preflight. If the approved Plan
08 contract creates a batch, Plan 08 owns that mutation and returns a bounded batch
identifier;
otherwise Plan 30 returns preflight findings without creating a batch. The UI then
opens the existing batch workflow only when a batch identifier is returned;
otherwise it displays preflight findings. The operation reports missing photo,
live-card, QR, template and centre-scope exclusions before generation. It does not
create card or QR records, mark cards printed, change physical status or create a
second batch model.

First red: backend and browser tests fail selected-ID handoff, duplicate selection,
missing-photo warning, cross-centre denial, batch-limit, changed-source revision,
retry and permission cases.

Verification: Plan 08/Decision 021 focused tests, frontend browser tests, output
checksum checks and independent card-lifecycle review.

Handoff: selected-ID contract and batch ID ownership returned to Plan 08/Decision
021, with no new card-table ownership in Plan 30.

### Package 4: Mutation Gate (Deferred)

This package remains deferred by this plan. Candidate actions include caller/queue
changes, sevadar retirement/status changes, assignment transitions, card voids and
document operations. Each candidate needs an explicit preview, action-specific
permission, bounded all-or-nothing transaction or a documented exception, operation
key, revision check, audit event and recovery path.

Spec 04 and Spec 06 already require atomic retirement and assignment transitions;
they must not be approximated by independent row PATCH requests. If Product approves
mutations, record a new decision or amend the owning spec, then split implementation
into a separately approved package or plan.

## Concrete Steps

1. Approve the action matrix, limits, output format, field policy and permissions.
2. Confirm Plan 09b document ZIP deferral and Plan 08/Decision 021 card ownership.
3. Capture disposable fixture baselines and first-red tests for Package 1.
4. Implement selection UI with keyboard, screen-reader and mobile behaviour.
5. Capture first-red backend export/authz tests, then implement Package 2 one
   operation at a time.
6. Add exact API contract, manifest, checksum, retention and audit evidence.
7. Reconcile selected-ID card handoff only after the Plan 08 dependency is ready.
8. Run independent QA on an immutable target SHA and resolve findings.
9. Update Spec 03/04/05/10/12 evidence and the parity register only for shipped
   outcomes. Do not mark deferred or unapproved mutations complete.

## Validation

- Focused backend: disposable SQLite via `.env.test`; migrations, bulk export/authz
  tests, redaction and cleanup tests pass with no unexpected skips.
- Broader backend: full pytest, Ruff check/format, mypy, OpenAPI contract and test
  database verification pass.
- Frontend: contract check, ESLint, TypeScript, Vitest, Prettier and build pass.
- Browser: `/sangat` and `/sevadars` at desktop and mobile; select, filter, paginate,
  clear, deny, export and recover from a failed download. Capture evidence under
  `evidence/testing/plan-30-*`.
- Security: two-centre fixtures prove selected IDs cannot cross scope; TOTP,
  permissions, redacted audit values, no raw tokens and no forbidden fields pass.
- Bounds: synthetic 500-record request stays within approved memory, archive byte,
  render-time and request-rate limits. Repeated operation keys do not duplicate
  outputs or audit lineage.
- Independent QA: bind target SHA, migration head, generated contract digest,
  output checksums, browser evidence and residual-risk disposition.

## Recovery

Package 1 has no authoritative mutation and can be disabled by hiding its action
bar. Package 2 output failures remove uncommitted temporary files, preserve audit
denials and return an explicit failed result; retries use an operation key and do
not duplicate a successful output. Expired transient archives are cleaned by a
bounded idempotent job. Package 3 leaves card state unchanged until the owned card
workflow records its result. Any approved mutation package must freeze the selected
revision, fail before commit on scope/count mismatch and restore from a verified
transaction boundary without partial hidden changes.

## Artefacts and Interfaces

Selection component and accessibility evidence, Pydantic request/response models,
OpenAPI/types, field manifests, permission matrix, output manifests/checksums,
audit action codes, retention policy, browser traces, backend tests, recovery notes
and Plan 08 card-handoff evidence.

## Final Evidence

- Backend routes: `POST /api/v1/sangat/bulk/export`,
  `POST /api/v1/sevadars/bulk/export`, `POST /api/v1/sevadars/bulk/profile-export`
  and `POST /api/v1/sevadars/bulk/id-card-preflight`.
- Every request uses a Pydantic model, explicit IDs, a 500-record cap, centre
  revalidation, soft-delete/status checks, source revision and exclusion manifest.
- CSV outputs retain existing formula neutralisation and provenance headers.
  Profile archives contain deterministic PDF entries plus `manifest.json` and
  enforce a 25 MB bound.
- `/sangat` and `/sevadars` now provide accessible page selection, bounded action
  bars, permission-gated selected CSV/profile/card actions and mobile-safe layout.
- ID-card preflight remains read-only. Existing Plan 08/Decision 021 batch and
  output lifecycle remains sole owner; no duplicate card tables or mutations added.
- Focused backend tests passed for selected exports, authz scope, archive manifest,
  card preflight and retry-safe bounds. Full backend result: `536 passed`.
- Frontend unit/component tests, coverage, lint, typecheck, format and production
  build passed. Browser harness passed `20` desktop/mobile tests, including selected
  Sangat and Sevadar actions.
- OpenAPI JSON and TypeScript contracts regenerated and verified. Compose config and
  image builds passed.
- General mutations, document/certificate ZIP export and card batch generation
  remain explicitly deferred to their owning decisions/plans.
