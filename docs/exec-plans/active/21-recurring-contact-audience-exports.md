# Recurring Contact Audience Exports

Status: Approved
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Date: 2026-08-01
Amended: 2026-10-31
Authority/spec: [Spec 22](../../product-specs/22-recurring-contact-audience-exports.md),
[Decision 026](../../decisions/026-recurring-contact-audience-exports.md)
Scope label: enhancement/security
Approval evidence: Owner approved this plan as final on 2026-10-31. It supersedes the
2026-08-01 draft. Other listed approvers have not reviewed it.
Feature branch:

## Purpose

Deliver the Comms Management workspace: bounded monthly audience evaluation,
privacy-reduced Google Contacts export, stable number-anchored `*N` positions and a
per-group change summary, without spreadsheets becoming source of truth.

## Progress

- [x] Trial run of the Decision 026 rules on a Melbourne snapshot (2026-10-31).
- [x] Decision 026 accepted; Spec 22 approved (owner, 2026-10-31).
- [ ] Golden Google Contacts sample approved.
- [x] Package 1 complete: migration 0140; local gate passed on 2026-11-01 after PR #328 (harness, lint, Prettier) and PR #329 (`next`, `follow-redirects` advisories) fixed develop. The full-tree npm audit gate still fails on development-only `undici`, `vite` and `zod`.
- [ ] Packages 1-3 complete with migration/browser evidence.
- [ ] Independent QA and rerun complete.

## Discoveries

- Current exports have no shared-number, phone normalisation, run/delta or
  pseudonymous label contract.
- More than 1,000 pool-team assignments require bounded server-side evaluation.
- Trial run (2026-10-26 snapshot): 1,625 sevadars held an active Pool seva; 691
  unique numbers qualified; 384 of 619 baseline numbers kept their positions.
- Trial run: most removals were sevadars whose Pool seva is now `CLOSED`, which is
  expected. Source data also holds `ACTIVE` seva rows with an end date and `INACTIVE`
  seva rows; both are data-entry errors to correct at source.
- Trial run: one test sevadar shares its mobile with a real sevadar, so test records
  are excluded by record, not by number.
- Trial run: some mobiles have no country code and are not Australian forms; they are
  invalid and need correction in SIMS.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-01 | Keep WhatsApp/device operations manual in first release. | No approved direct provider/device integration exists. | SIMS generates package/delta; the operator marks the run applied. |
| 2026-08-01 | Separate phone package from restricted reconciliation. | Phone operator does not need identities or attendance. | Distinct permissions, outputs and audit events. |
| 2026-10-31 | Anchor `*N` positions to numbers and reuse freed positions. | Keeps groups full with the minimum WhatsApp changes. | Replaces person-anchored, never-reused aliases. |
| 2026-10-31 | Make every rule value a UI parameter, including day/time exclusions. | Rules change; hardcoded values need code changes. | The audience revision is stored and pinned per run. |
| 2026-10-31 | Exclusion and inclusion lists by number or by sevadar. | Opt-outs are per number; test records share real numbers. | No hardcoded IDs in code. |
| 2026-10-31 | Baseline moves only when a run is marked `APPLIED`; first baseline from CSV. | A generated run may never reach the phone. | Next month compares with what the phone holds. |
| 2026-10-31 | New `comms.*` permissions, granted to centre admin and coordinator roles first. | Owner adjusts role grants after release. | Role grants are data, not code. |
| 2026-10-31 | Package 1 has no per-mutation operation key and no source-revision hash. | A duplicate POST already gets 409 from the unique audience name and active entry keys. Runs, which pin the hash, start in Package 2. | Both move to Package 2. |

## Non-goals

- Sending WhatsApp messages, editing device contacts or claiming message delivery.
- Replacing Member, assignment or attendance source models.
- Committing real management/test phone numbers to fixtures or Git.
- Treating labels as anonymisation or authentication identifiers.
- Correcting seva status data inside this feature.

## Context and Contracts

- Consume Spec 03 member phone fields, Spec 06 assignments, Spec 07 attendance, Spec
  10 output provenance, Plan 10 audit writer and Plan 12 integrity.
- Own only audience parameters, exclusion/inclusion entries, runs, positions, delta,
  outputs and the Comms Management UI.
- Keep the attendance criterion in one service module behind a narrow interface,
  ready to move to a shared selector later.
- Every mutation uses a Pydantic model, centre scope, operation key and revision
  checks.
- Full source cohort stays server-side. Phone output receives minimum fields.

## Ordered Packages

### Package 1: Parameters, Lists and Selection

Prerequisite: Decision 026 accepted. Add the audience model (its version is a
`revision` integer with audit history), the exclusion/inclusion entry models,
`comms.*` permissions and forward migration. Add the cohort, membership modes,
status filters, attendance criterion with day/time exclusions, number normaliser,
landline/dummy removal and deduplication. First red: `test_comms_audience_selection.py`
fails membership-mode, zero-attendance, day/time boundary, ignored-area, exclusion,
inclusion, number-handling and cross-centre cases. Handoff: schema, parameter matrix
and source-revision hash.

### Package 2: Positions, Baseline and Delta

Prerequisite: Package 1. Add the run and run-contact models with a forward migration,
CSV baseline import, number-anchored position assignment with freed-position reuse,
groups, per-group delta and compare-and-swap apply/discard. Report seva data errors
(`ACTIVE` seva with an end date, `INACTIVE` seva) for correction. Add the
per-mutation operation key and the source-revision hash moved from Package 1. First
red: `test_comms_positions.py` fails retained, freed, refilled, appended,
duplicate-baseline, not-applied, concurrent-apply and replay cases.
Handoff: run and delta manifests.

### Package 3: Outputs and Workspace

Prerequisite: Packages 1/2 plus generated-output/audit handoffs. Add the versioned
Google Contacts adapter, operator summary ("Action needed" first), restricted
reconciliation report, download policy and the Comms Management UI. Add
`comms.export` and `comms.reconciliation.export` to `PRIVILEGED_PERMISSIONS`. First
red: `test_comms_exports.py` and frontend critical-flow tests fail golden headers,
forbidden fields, permissions, formula safety, expiry and the monthly browser
journey. Handoff: exact-byte digests and import/browser evidence.

## Concrete Steps

1. Approve authorities, golden sample, defaults, limits and TTL.
2. Create package branch and capture red tests before setting plan `Active`.
3. Implement one package per atomic PR; reconcile migration and evidence before the
   next.
4. Build all UI changes with the project `impeccable` skill.
5. Run the Google Contacts import test on a non-production test account/device.
6. Independent QA reviews privacy separation, monthly delta and recovery.

## Validation

- Backend test DB guard, migrations, focused tests, full pytest, ruff and mypy.
- Frontend lint, typecheck, unit tests, build and desktop/mobile browser flow.
- Runtime Compose with a synthetic >1,000-person pool cohort under approved limits.
- Security: role/centre deny matrix, no forbidden phone-package fields/log values,
  expired-link denial and cleanup.
- Independent QA binds immutable SHA, migration head, audience revision, sample
  version and output digests.

## Recovery

Stop run creation; preserve applied runs and positions. Failed package migration
restores verified backup and source counts. Discarded or partial runs never move the
baseline. Revoke a leaked artefact and preserve redacted incident/audit evidence.

## Artefacts and Interfaces

Audience revision, source/run hashes, position and delta manifests, Google golden
CSV, operator summary, restricted report, import instructions, browser evidence,
migration/recovery and QA.

## Final Evidence

Approvals, commands/results, limits, migrations, output digests, device import proof,
apply records, QA disposition, skipped checks and risks.
