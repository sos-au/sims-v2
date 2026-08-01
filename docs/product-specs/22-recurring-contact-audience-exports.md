# Recurring Contact Audience Exports

Status: Draft
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Last reviewed: 2026-08-01
Primary scope label: enhancement
Domain labels: reports, contacts, attendance, assignments, privacy
Target phase: After authoritative assignment and attendance selectors
Authority: `decisions/012-centre-topology-and-gated-check-in.md`,
`decisions/013-utc-time-and-server-pdf-provenance.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/018-audit-writer-and-database-enforcement.md`,
`decisions/026-recurring-contact-audience-exports.md`

## Outcome

Authorised centre operators complete monthly WhatsApp broadcast-list preparation
from one reproducible SIMS workflow, with configurable team/attendance criteria,
stable private aliases, international-phone handling and reviewed additions/removals.

## Authority

- Decision 026 remains `Review`; this spec cannot advance to `Approved` until it is
  accepted and open privacy/product questions close.
- Spec 03 owns raw/normalised/shared phone semantics. Spec 06 owns effective-dated
  team assignment. Spec 07 owns attendance criteria. Spec 10 owns generic output
  provenance and export safety.
- Plan 21 owns audience policy/snapshot/delta/export implementation. It consumes
  Plan 09 tested attendance-criteria selector and Plan 10/08 generated-output/audit
  handoffs; it does not own member, assignment or attendance writes.

## Implementation Status

- Implemented today: raw contact fields, assignment/attendance data and limited
  feature-specific exports.
- Not implemented: contact audience policy, E.164 authority, shared-number review,
  pseudonymous aliases, supplemental recipients, monthly snapshots/deltas, Google
  Contacts adapter and phone-operator completion record.
- Known risk: existing contact-rich exports use broad read permissions and no common
  contact-preference or field-shaping contract.

## Scope

- Centre-scoped saved audience policy and version history.
- Effective team membership modes and optional reusable attendance criteria.
- Purpose/preference-aware contact selection and international phone validation.
- Shared-number deduplication/review and protected supplemental recipients.
- Stable pseudonymous alias register.
- Full monthly snapshot, compatible delta and policy-change full refresh.
- Google Contacts CSV and restricted reconciliation report.
- Preview, approval, publication, download, manual completion and exception history.
- Direct WhatsApp messaging/contact sync and provider delivery tracking are out.

## Contracts

- API boundary uses typed Pydantic models. No raw request bodies or client-computed
  eligibility, alias or delta authority.
- Evaluation begins with complete assignment cohort and left-joins attendance so zero
  counts remain present.
- Every policy pins selected centre/event/team IDs, membership mode, as-of date,
  attendance selector version, contact rule, supplemental revision and output adapter.
- Published snapshots and alias assignments are immutable/superseded. Current pointer
  changes through compare-and-swap after all review items resolve.
- Alias register, supplemental recipients and snapshot/reconciliation links are
  personal-data operational records, not generated-output TTL records. Audience policy
  defines approved retention and legal hold before activation. While audience active,
  retain minimum current anchor/alias continuity; after retirement, purge direct
  person/phone links by approved deadline and keep only redacted counts/hashes/audit.
  Historical snapshots follow same bounded direct-link purge; immutable metadata does
  not justify indefinite personal linkage.
- One E.164 number produces one phone row. Shared-person links remain in restricted
  evidence, not phone package.
- Alias continuity uses stable anchor. Ambiguous shared-number or person continuity is
  manual review; alias slots never recycle across unrelated anchors.
- Supplemental recipients require type (`MANAGEMENT` or `TEST`), protected phone,
  owner, reason, effective range and review expiry. Real recipient either links to
  authoritative Member contact preference, or stores separately approved broadcast
  purpose state (`PERMITTED`, `BLOCKED`, `UNKNOWN`), approval evidence/revision and
  number-level suppression. `UNKNOWN`/`BLOCKED`/suppressed cannot export. Real values
  never enter fixtures.
- Delta compares compatible published snapshots and distinguishes add, remove, phone
  change, unchanged and review. Incompatible policy/parser/scope version forces full
  refresh.
- Output follows Spec 10 provenance, formula safety, bounds, checksum, classification,
  TTL, cleanup and access evidence.
- Phone package exposes alias + E.164 only. Restricted report access is separate and
  cannot be inferred from phone-package permission.

## UX

- Monthly workspace defaults to approved policy and last published baseline.
- Policy summary uses plain labels and exact attendance statement, for example
  `More than 2 attendance days in previous 18 calendar months`.
- Team filter exposes `selected team only`, `selected team plus any other team`, and
  `selected team regardless of other teams` without requiring boolean logic.
- Preview groups exclusions/review reasons and shows delta counts before personal
  details. Restricted details open only to permitted reviewer.
- Phone operator instructions show aliases to add, remove or update and allow manual
  completion/exception attestation. They do not expose real names.
- Empty, first-run, stale-policy, large-change, expired-output and retry states are
  explicit. Workspace is keyboard-complete and responsive.

## Acceptance

- [ ] All Decision 026 audience, phone, alias, snapshot and output evidence passes.
- [ ] Pool audience above 1,000 assignments completes within approved bounds.
- [ ] Membership-mode and attendance criteria use source specs without duplicated
  business logic.
- [ ] Shared phone exports once and conflicting preference/country enters review.
- [ ] Supplemental management recipient exports only with current `PERMITTED`
  purpose evidence and no suppression; unknown/blocked/expired state is excluded.
- [ ] Stable alias and `PHONE_CHANGED` survive monthly recurrence; unrelated person
  never inherits retired alias.
- [ ] Phone-only operator cannot access real-name reconciliation report.
- [ ] Google Contacts output matches approved golden sample and imports without
  manual column edits.
- [ ] First baseline, compatible delta, incompatible full refresh and stale publish
  have deterministic tested outcomes.
- [ ] Centre/satellite, permission, PII logging, formula, checksum, expiry, cleanup,
  concurrency and replay tests pass.
- [ ] Audience retirement and retention tests purge supplemental phones, snapshot
  person links and alias anchors after hold checks while preserving redacted audit;
  active audience keeps only minimum continuity data under reviewed schedule.
- [ ] Browser test covers monthly pool-team journey through completion attestation.

## Test First

- Build synthetic fixtures for shared Australian number, `04`/`+61` equivalence,
  Indian/international number, uncertain country, opt-out, multi-team membership,
  zero/boundary attendance, changed phone, management and reserved test recipient.
- First failing service tests cover each membership mode, attendance threshold,
  alias continuity, shared-number review and snapshot compatibility.
- API tests cover Pydantic validation, cross-centre IDs, stale revisions, idempotency,
  output permissions and bounded generation.
- Golden CSV test covers headers, UTF-8, aliases, E.164, quoting/formula safety and
  no forbidden fields.
- Browser evidence covers policy summary, reason review, delta and separate downloads.

## Implementation Plan

1. Accept Decision 026; approve Spec 03/06/07 source contracts and Google sample.
2. Resolve phone-derived tenure-file privacy blocker; record disposition.
3. Add policy, supplemental recipient, alias, run/snapshot/review/delta schemas through
   forward migration and owner-approved Plan 12 integrity handoff.
4. Add bounded assignment/contact cohort composition and preview service; consume
   accepted Plan 09 attendance-criteria selector without reimplementing it.
5. Add compare-and-swap publication and stable alias/delta service.
6. Add protected Google Contacts and reconciliation output adapters.
7. Add monthly workspace, completion attestation, fixtures, browser and independent QA.

## Recovery

Disable new runs without deleting published snapshot/alias history. Failed or stale
run never changes current pointer. Restore verifies snapshot/alias counts and hashes.
Leaked output revokes download, triggers incident handling and cleanup; aliases are
not rotated unless approved because silent rotation harms device reconciliation.
Audience retirement stops new runs and starts operational-record retention/purge; it
does not preserve direct contact links indefinitely for recovery convenience.

## Final Evidence

Decision/spec approvals, policy/golden sample, privacy blocker disposition, schema and
migration reconciliation, selector/alias/delta tests, output digests, browser import
evidence, permissions, audit/retention cleanup, independent QA and residual risks.
