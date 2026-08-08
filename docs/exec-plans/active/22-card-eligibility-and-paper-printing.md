# Card Eligibility and Paper Printing

Status: Active
Owner: Lead developer
Approvers: Centre Operations, Card Operations, Product, Privacy, Security, Finance, QA
Date: 2026-08-01
Authority/spec: [Spec 23](../../product-specs/23-card-eligibility-and-paper-printing.md),
[Decision 027](../../decisions/027-card-eligibility-and-paper-printing.md)
Scope label: enhancement
Approval evidence: User approved Decision 027 on 2026-08-08. Spec 23 remains a
separate approval gate for final acceptance.
Feature branch:

## Purpose

Add policy-driven card request evaluation and calibrated duplex/A3 paper print
modes **after** Decision 021 batch foundation (Plan 08 Package 2b), without
duplicating temporary-card or attendance data. Does **not** own baseline Paper
Print (PDF) or Badgy Print (XLSX) — those remain Plan 08 Package 2b / PAR-015.

## Progress

- [x] Decision 027 accepted; Specs 05/07 approved. Spec 23 approval remains open.
- [x] Plan 08 Package 2b card batch/PDF/Badgy handoff accepted; Plan 07
  temporary-card and Plan 09 tested attendance-criteria selector handoffs remain
  open for enhancement packages.
- [ ] Centre policy, permissions, costs and A4/A3 golden geometry approved.
- [ ] Packages 1-3 complete with physical/browser evidence.
- [ ] Independent QA and rerun complete.

## Gate (2026-08-05)

Implementation under this plan is no longer blocked by Decision 027. Spec 23
still forbids final Approved status until its separate acceptance. Named product
request for Paper/Badgy downloads remains owned by Plan 08 Package 2b, not this
plan.

Required before final acceptance:
1. Spec 23 Approved.
2. Plan 08 Package 2b shipped (batch + Paper/Badgy baseline).
3. Plan 07 temporary-card and Plan 09 attendance-selector handoffs available for
   Package 1 eligibility work.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-01 | Attendance gate applies only when centre explicitly enables PVC policy. | Thresholds differ and current baseline has no gate. | Default preserves approved Decision 021 behaviour. |
| 2026-08-01 | Duplex output requires calibrated printer profile. | Driver flip/margin behaviour differs. | No generic unverified duplex PDF. |
| 2026-08-08 | Decision 027 accepted by Product Owner. | Centre policy and calibrated output work may proceed under this plan; Spec 23 remains a separate gate. | Plan 22 is Active; baseline Paper/Badgy remains Plan 08. |

## Non-goals

- Rebuilding Decision 021 card/batch/output/distribution models.
- Owning Decision 022 temporary subject/card credentials.
- Direct printer control, nationality-based eligibility or automatic PVC denial.
- Replacing Spec 07 attendance selectors.

## Context and Contracts

- Consume Plan 08 permanent card/batch/output and Plan 07 temporary-card handoff.
- Own card-issue policy/request/evaluation and paper printer-profile/calibration
  schema, services, API/UI and pure layout/render transforms. Plan 08 owns generated
  output orchestration, artefact persistence, retention and card batch links.
- Plan 12 adds final cross-cutting constraints after owner migration handoff.
- Every package keeps generation separate from physical print result.

## Ordered Packages

### Package 1: Request and Eligibility

Add policy/request/evaluation schemas, Spec 07 selector integration, permissions and
queue. First red: `test_id_card_requests.py` fails policy disabled/enabled, threshold,
missing evidence, stale result, short-stay and override cases. Handoff: schema,
attendance snapshot contract, permission/state matrix.

### Package 2: Media Handoff and Batch UX

Add PVC/paper/temporary decisions, Plan 07/08 handoffs, bounded mixed batch and cost
preview. First red: service/API/browser tests fail fake permanent temp card, partial
decision, replay and item explanation cases. Handoff: approved request IDs/media into
Decision 021 batch or Decision 022 issue flow.

### Package 3: Paper Render Profiles

Add printer profile/calibration while preserving existing A4 fold-and-sleeve output;
add optional A4/A3 duplex/manual-two-pass adapters, preview and instructions. First
red: `test_paper_card_rendering.py` fails baseline fold/sleeve, page/flip,
front-back transform, multi-sheet pairing, partially filled final sheet, manual
reinsertion, margins, crop marks, checksum and uncalibrated denial. Handoff:
golden PDFs, measured registration and print-result evidence.

## Concrete Steps

1. Approve authorities, samples, thresholds, permissions and physical tolerances.
2. Capture first-red evidence and set plan `Active` only with Plan 07/08/09 handoffs.
3. Implement one package/atomic PR and reconcile migration/output before next.
4. Test physical A4/A3 profiles on named supported printers without personal data.
5. Independent QA reruns state, permissions, browser and physical evidence.

## Validation

- Test DB guard, migrations, focused/full backend tests, ruff and mypy.
- Frontend lint/type/test/build and card-request critical browser flow.
- Golden raster/geometry checks plus measured paper proof for each supported profile.
- BADGY/simplex baseline regression and partial-print/retry tests.
- Independent QA binds SHA, migration head, policy/template/printer versions and
  output digests.

## Recovery

Feature-disable request gate or duplex profile without deleting evidence. Existing
Decision 021 paths remain available where policy permits. Bad calibration revokes
profile for future generation; prior outputs stay immutable. Restore verifies request,
batch and output counts/hashes.

## Artefacts and Interfaces

Policy/permission/state matrices, attendance snapshots, migration reports, request
API/client, Plan 07/08 handoffs, golden/physical print evidence, cost versions and QA.

## Final Evidence

Approvals, commands/results, migrations, thresholds, output digests, physical
registration, browser flow, recovery, QA disposition, skipped checks and risks.
