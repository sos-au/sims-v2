# Recurring Contact Audience Exports

Status: Approved
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Approval evidence: Owner approved this spec as final on 2026-10-31. It supersedes the
2026-08-01 draft. Other listed approvers have not reviewed it.
Last reviewed: 2026-10-31
Primary scope label: enhancement
Domain labels: reports, contacts, attendance, assignments, privacy
Target phase: After Decision 026 acceptance
Authority: `decisions/012-centre-topology-and-gated-check-in.md`,
`decisions/013-utc-time-and-server-pdf-provenance.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/018-audit-writer-and-database-enforcement.md`,
`decisions/026-recurring-contact-audience-exports.md`

## Outcome

Authorised centre operators complete monthly WhatsApp community preparation from one
reproducible SIMS workflow named **Comms Management**, with UI-configurable team,
attendance and day/time criteria, persistent exclusion and inclusion lists, stable
number-anchored `*N` labels, phone validation and a per-group change summary.

## Authority

- Decision 026 is `Accepted` (2026-10-31). Each open question in Decision 026 must
  close before the package that depends on it starts.
- Spec 03 owns raw member phone fields. Spec 06 owns team assignment. Spec 07 owns
  attendance capture. Spec 10 owns generic output provenance and export safety.
- Plan 21 owns audience parameters, lists, runs, positions, delta and export
  implementation. Until a shared attendance-criteria selector exists, Plan 21 keeps
  the criterion (window, threshold, day/time exclusions) in one service module
  behind a narrow interface, so it can move later without behaviour change. Plan 21
  does not own member, assignment or attendance writes.

## Implementation Status

- Implemented today: raw contact fields, assignment/attendance data and limited
  feature-specific exports.
- Trial run: on 2026-10-31 the Decision 026 rules ran ad hoc, outside the app, against
  a Melbourne data snapshot dated 2026-10-26. The evidence stays outside Git because
  it holds personal data.
- Not implemented: audience parameters, phone normalisation, exclusion/inclusion
  lists, `*N` positions, runs and baseline, Google Contacts adapter, operator summary
  and restricted reconciliation report.
- Known risk: existing contact-rich exports use broad read permissions and no common
  contact-preference or field-shaping contract.
- Known data issues found by the trial run: `ACTIVE` seva rows with an end date and
  `INACTIVE` seva rows (only `CLOSED` is valid for ended seva).

## Scope

- Centre-scoped saved audience parameters and version history, all editable in the
  UI: category, team, membership mode, status filters, attendance threshold, window,
  day/time exclusions, ignored areas and group size.
- Persistent exclusion and inclusion lists, by number or by sevadar.
- Phone normalisation, landline and dummy-number removal, shared-number ownership and
  international alternate-number substitution.
- Number-anchored `*N` positions with freed-position reuse and groups.
- Runs (`GENERATED`, `APPLIED`, `SUPERSEDED`, `DISCARDED`), CSV-seeded first baseline
  and per-group delta.
- Google Contacts CSV, operator summary and restricted reconciliation report.
- Direct WhatsApp messaging/contact sync and provider delivery tracking are out.

## Contracts

- API boundary uses typed Pydantic models. No raw request bodies or client-computed
  eligibility, position or delta authority.
- Evaluation begins with the complete team cohort and left-joins attendance so zero
  counts remain present.
- Attendance counts distinct days per sevadar. A day is the attendance date in the
  centre timezone, weekends included. Several check-ins on one day count once. An
  attendance row without a check-in time is a data error: it is not counted and is
  listed for correction.
- Every run pins centre, as-of date, audience revision, list revisions, number
  normaliser version and output adapter.
- Applied runs are immutable. Only applying a run moves the baseline; apply uses a
  compare-and-swap on the current baseline.
- Exclusion/inclusion entries, positions and run contacts are personal-data
  operational records, not generated-output TTL records. The audience defines
  approved retention and legal hold before activation. While the audience is active,
  keep the minimum current baseline; after retirement, purge direct person/phone
  links by the approved deadline and keep only redacted counts, hashes and audit.
- One E.164 number produces one phone row. Shared-person links stay in the restricted
  report, not the phone package.
- A position belongs to a number. A retained number keeps its position; freed
  positions are refilled lowest first by new numbers in card-ID order; remaining new
  numbers follow the highest position.
- A number exclusion removes every holder of the number. A sevadar exclusion removes
  only that record. Inclusion entries are always added and bypass every other rule:
  team, attendance, sevadar status, member status, member centre and the exclusion
  list. A sevadar inclusion whose mobile is missing, invalid, landline or dummy cannot
  be exported and goes under "Action needed". The same target cannot be on both
  lists. A list entry number must be a valid Australian mobile or an international
  number; landline, dummy and invalid numbers are rejected. No rule value or ID is
  hardcoded.
- Output follows Spec 10 provenance, formula safety, bounds, checksum,
  classification, TTL, cleanup and access evidence.
- The phone package exposes `*N` and E.164 only. Restricted report access is
  separate and cannot be inferred from phone-package permission.

## UX

- Comms Management sits under People, next to Phone Tree.
- The workspace defaults to the saved audience and the last applied baseline. A
  first run asks for the current Google Contacts CSV to seed the baseline.
- Parameter summary uses plain labels and the exact attendance statement, for
  example `At least 1 attendance in the previous 18 months`.
- Day/time exclusions show one row per weekday: no exclusion, full day, or from a
  time, and who it applies to (all sevadars or other-seva holders).
- Team filter exposes the four membership modes in plain words without boolean logic.
- The run view shows "Action needed" first, then totals, then per-group removals and
  additions. Screens may show names and numbers to users with `comms.read`. Only the
  Google Contacts CSV must hold no name or ID.
- The operator summary shows `*N` labels and numbers only, never real names.
- Empty, first-run, large-change, expired-output and retry states are explicit. The
  workspace is keyboard-complete and responsive.

## Acceptance

- [ ] All Decision 026 audience, phone, position, run and output evidence passes.
- [ ] Pool audience above 1,000 assignments completes within approved bounds.
- [ ] Each membership mode, the threshold, the window and every day/time exclusion
  rule return the expected cohort. Several check-ins on one day count once; a row
  without a check-in time is not counted and is listed for correction.
- [ ] A shared phone exports once; missing, invalid, landline and dummy numbers are
  not exported and appear under "Action needed".
- [ ] Exclusion by number and by sevadar, and inclusion entries, behave as specified:
  an inclusion bypasses every other rule, an unusable inclusion mobile appears under
  "Action needed", and a list number that is a landline, dummy or invalid is rejected.
- [ ] Retained numbers keep positions across monthly runs; freed positions are reused.
- [ ] A phone-only operator cannot access the reconciliation report.
- [ ] Google Contacts output matches the approved golden sample and imports without
  manual column edits.
- [ ] CSV-seeded baseline, generated-not-applied run and concurrent apply have
  deterministic tested outcomes.
- [ ] Centre/satellite, permission, PII logging, formula, checksum, expiry, cleanup,
  concurrency and replay tests pass.
- [ ] Audience retirement and retention tests purge list entries and run contacts
  after hold checks while preserving redacted audit.
- [ ] Browser test covers the monthly pool journey from parameters to `APPLIED`.

## Test First

- Build synthetic fixtures for a shared Australian number, `04`/`+61` equivalence, an
  international number, a number with no country code, an Australian landline, a
  dummy mobile, an opt-out number, a test record sharing a real number, multi-team
  membership inside and outside the category, an ignored area, zero and boundary
  attendance, several check-ins on one day, a row without a check-in time, Sunday and
  Wednesday 17:59/18:00 check-ins, a committee recipient, and an inclusion for a
  sevadar with an invalid mobile.
- First failing service tests cover each membership mode, threshold, day/time rule,
  exclusion type, number handling, position reuse and baseline movement.
- API tests cover Pydantic validation, cross-centre IDs, stale revisions, idempotency,
  output permissions and bounded generation.
- Golden CSV test covers headers, UTF-8, labels, E.164, quoting/formula safety and no
  forbidden fields.
- Browser evidence covers the parameter summary, "Action needed", per-group changes,
  separate downloads and apply.

## Implementation Plan

1. Accept Decision 026; approve the Google Contacts golden sample.
2. Add the audience (with a `revision` integer and audit history), exclusion/inclusion
   entry and `comms.*` permission schemas through a forward migration.
3. Add the bounded cohort, attendance criterion and number-handling service.
4. Add the run and run-contact schemas (with their own forward migration), positions,
   baseline import, delta and compare-and-swap apply.
5. Add the Google Contacts, operator summary and reconciliation output adapters.
6. Add the Comms Management workspace, fixtures, browser evidence and independent QA.

## Recovery

Disable new runs without deleting applied runs or positions. A failed or discarded
run never moves the baseline. Restore verifies run and position counts and hashes.
A leaked output revokes download and triggers incident handling and cleanup.
Positions are not reassigned outside a run, because silent change harms device
reconciliation. Audience retirement stops new runs and starts operational-record
retention and purge.

## Final Evidence

Decision/spec approvals, golden sample, schema and migration reconciliation,
criterion/position/delta tests, output digests, browser import evidence, permissions,
audit/retention cleanup, independent QA and residual risks.
