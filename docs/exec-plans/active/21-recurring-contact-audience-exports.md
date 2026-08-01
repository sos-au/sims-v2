# Recurring Contact Audience Exports

Status: Draft
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Date: 2026-08-01
Authority/spec: [Spec 22](../../product-specs/22-recurring-contact-audience-exports.md),
[Decision 026](../../decisions/026-recurring-contact-audience-exports.md)
Scope label: enhancement/security
Approval evidence:
Feature branch:

## Purpose

Deliver bounded monthly audience evaluation, privacy-reduced Google Contacts export
and stable snapshot delta without spreadsheets becoming source of truth.

## Progress

- [ ] Decision 026 accepted; Specs 03/06/07/10/22 approved; Plan 09 tested
  attendance-criteria selector handoff accepted.
- [ ] Privacy review closes phone-derived tenure-file blocker.
- [ ] Golden Google Contacts sample and audience policies approved.
- [ ] Packages 1-3 complete with migration/browser evidence.
- [ ] Independent QA and rerun complete.

## Discoveries

- Current exports have no shared-number, international normalisation, snapshot/delta
  or pseudonymous alias contract.
- More than 1,000 pool-team assignments require bounded server-side evaluation.
- Existing phone-derived tenure JSON must not become alias/matching input.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-01 | Keep WhatsApp/device operations manual in first release. | No approved direct provider/device integration exists. | SIMS generates package/delta and records operator attestation only. |
| 2026-08-01 | Separate phone package from restricted reconciliation. | Phone operator does not need identities or attendance. | Distinct permissions, outputs and audit events. |

## Non-goals

- Sending WhatsApp messages, editing device contacts or claiming message delivery.
- Replacing Member, assignment or attendance source models.
- Committing real management/test phone numbers to fixtures or Git.
- Treating aliases as anonymisation or authentication identifiers.

## Context and Contracts

- Consume Spec 03 E.164/preference, Spec 06 effective assignments, Spec 07 attendance
  criteria, Spec 10 output provenance, Plan 10 audit writer and Plan 12 integrity.
- Own only contact-audience policy, supplemental recipient, alias, run/snapshot,
  review, delta, output-link and completion-attestation models/services/UI.
- Every mutation uses Pydantic model, centre scope, operation key and revision checks.
- Full source cohort stays server-side. Phone output receives minimum fields.

## Ordered Packages

### Package 1: Policy, Selector and Privacy Foundation

Prerequisite: accepted/approved authorities, privacy-blocker disposition and accepted
Plan 09 attendance-criteria API/service/golden-fixture handoff. Add audience
policy/supplemental/alias/run models, migrations, assignment/contact audience
composition and
synthetic fixtures. First red: `test_contact_audience_policy.py` fails membership,
zero-attendance, E.164, shared-number, preference and cross-centre cases. Handoff:
schema, policy matrix, source-revision/hash and Plan 12 constraints.

### Package 2: Snapshot, Alias and Delta

Prerequisite: Package 1. Add review queue, stable anchor/alias assignment, immutable
snapshot, compatible delta, stale-publish compare-and-swap and replay handling. First
red: `test_contact_audience_delta.py` fails add/remove/change, alias reuse,
incompatible policy, concurrency and crash cases. Handoff: snapshot/delta manifests.

### Package 3: Outputs and Monthly Workspace

Prerequisite: Packages 1/2 plus generated-output/audit handoffs. Add versioned Google
CSV adapter, restricted reconciliation output, download policy, UI and completion
attestation. First red: `test_contact_audience_exports.py` and frontend critical-flow
tests fail golden headers, forbidden fields, permissions, formula safety, expiry and
monthly browser journey. Handoff: exact-byte digests and import/browser evidence.

## Concrete Steps

1. Approve authorities, golden sample, policy examples, limits and TTL.
2. Create package branch and capture red tests before setting plan `Active`.
3. Implement one package/atomic PR; reconcile migration and evidence before next.
4. Run Google Contacts import test on non-production test account/device.
5. Independent QA reviews privacy separation, monthly delta and recovery.

## Validation

- Backend test DB guard, migrations, focused tests, full pytest, ruff and mypy.
- Frontend lint, typecheck, unit tests, build and desktop/mobile browser flow.
- Runtime Compose with synthetic >1,000-person pool cohort under approved limits.
- Security: role/centre deny matrix, no forbidden phone-package fields/log values,
  expired-link denial and cleanup.
- Independent QA binds immutable SHA, migration head, policy/sample versions and
  output digests.

## Recovery

Stop run creation; preserve published snapshots/aliases. Failed package migration
restores verified backup and source counts. Stale/partial runs never move current
pointer. Revoke leaked artefact and preserve redacted incident/audit evidence.

## Artefacts and Interfaces

Policy versions, source/snapshot hashes, alias and delta manifests, Google golden CSV,
restricted report, import instructions, browser evidence, migration/recovery and QA.

## Final Evidence

Approvals, privacy disposition, commands/results, limits, migrations, output digests,
device import proof, completion attestation, QA disposition, skipped checks and risks.
