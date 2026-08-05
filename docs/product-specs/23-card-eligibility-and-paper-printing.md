# Card Eligibility and Paper Printing

Status: Draft
Owner: Lead developer
Approvers: Centre Operations, Card Operations, Product, Privacy, Security, Finance, QA
Last reviewed: 2026-08-01
Primary scope label: enhancement
Domain labels: id cards, attendance, printing, paper, pvc
Target phase: After Decision 021 card-batch foundation
Authority: `decisions/013-utc-time-and-server-pdf-provenance.md`,
`decisions/021-id-card-batch-and-distribution-lifecycle.md`,
`decisions/022-attendance-intake-reconciliation-and-temporary-cards.md`,
`decisions/027-card-eligibility-and-paper-printing.md`

## Outcome

Card operators evaluate PVC requests in one queue, offer explicit lower-cost paper
or temporary paths where appropriate, and generate calibrated simplex or duplex
paper sheets without manual per-profile attendance checks.

## Authority

- Decision 027 is `Review`; this spec **cannot** advance to `Approved` and Plan 22
  **cannot** become Active until Decision 027 is Accepted by named approvers.
- Spec 05 and Plan 08 own permanent card/batch/output persistence and generation
  orchestration, including baseline **Paper Print (PDF)** and **Badgy Print
  (XLSX)** (Package 2b / PAR-015). This spec and Plan 22 own request eligibility,
  media recommendation, printer profiles and pure paper layout/render transforms
  for calibrated duplex/A3 modes handed to Plan 08 output lifecycle.
- Spec 07/Plan 09 own attendance metric/selector. Decision 022/Plan 07 own temporary
  subjects/cards.
- Product evidence received 2026-08-05 (legacy `idcard-generation` PDF, Badgy
  sample XLSX, Decision 021) is sufficient to pin Package 2b adapters under Spec
  05; it is **not** sufficient to Accept Decision 027 or Approve this spec.

## Implementation Status

- Current v2 has physical ID-card register (Plan 08 Package 2a) but no card
  request queue, PVC eligibility policy, printer-profile calibration or duplex
  sheet generator.
- **Baseline** Paper Print (PDF) and Badgy Print (XLSX) batch downloads are
  Decision 021 / Spec 05 / Plan 08 Package 2b (PAR-015). They are **out of scope
  for this spec** until that package ships; this spec must not be used to approve
  or implement those adapters.
- This enhancement adds attendance gate, A3 duplex registration, paper/PVC
  recommendation and cost preview **after** Decision 027 is Accepted and Plan 08
  Package 2b baseline exists.

## Scope

- Effective centre card-issue policies and optional PVC attendance gate.
- Card request queue, evaluation snapshot, recommendation, decision and override.
- PVC permanent, paper permanent and temporary-card handoff.
- Short-stay review based on declared operational dates/reason, not nationality.
- Versioned printer profiles and modes: retained A4 fold-and-sleeve output, optional
  calibrated A4/A3 duplex sheet output and optional manual two-pass output. A3 is not
  assumed for existing fold-and-sleeve output until separate template/profile approval.
- Geometry, calibration, preview, finishing instructions and golden PDFs.
- Cost estimates by policy/media for batch planning only.
- Decision 021 batch/print/distribution remains permanent-card authority.

## Contracts

- All request/evaluation/approval/render mutations use Pydantic models, centre scope,
  expected revisions and idempotency keys.
- Evaluation consumes Spec 07 selector and freezes policy/input versions. UI cannot
  submit its own attendance count.
- Request decision and card/batch state remain separate. Approved temporary outcome
  creates no permanent card row.
- Re-evaluation appends result and preserves prior decision. Stale approval fails.
- Dedicated override permission/reason required; ordinary card write cannot bypass.
- Temporary handoff accepts provisional subjects only. Known permanent profiles use
  paper, PVC, defer or reject outcomes.
- Printer profile must be approved/calibrated for exact page/output/flip combination.
  Calibration revision records printer/driver fingerprint, measured result,
  approved-at, optional valid-until and revocation. Final duplex generation rejects
  unsupported, revoked or past-valid-until calibration. SIMS does not claim automatic
  hardware/driver detection: authorised card operations must revoke calibration and
  record a new measured revision after any reported printer, driver, firmware or
  workstation-layout change.
- Output uses immutable template/printer-profile/input versions and exact-byte
  checksum. Physical print result remains explicit item-level action.
- Unit cost and avoided-cost estimate are informational, currency/version labelled
  and absent from eligibility decision logic.

## UX

- Queue groups `Eligible PVC`, `Review`, `Paper/temporary recommended`, `Deferred`
  and `Rejected`; filters preserve exact policy summary.
- Each row shows attendance result and missing requirement reason without exposing
  unrelated attendance history.
- Bounded bulk evaluation/approval gives item preview and mixed-result report.
- Media choice explains permanent paper versus temporary credential.
- Sheet preview shows page size, sides, flip, cards/sheet, scale, crop marks and
  expected total cost. Calibration warning blocks final output.
- Print instructions remain available with output and support keyboard/mobile review;
  print-layout preview targets desktop.

## Acceptance

- [ ] Decision 027 request, eligibility, media, permission and print evidence passes.
- [ ] Same attendance policy snapshot gives same result in card queue and Spec 07
  selector, including zero/boundary/reversal/provisional cases.
- [ ] Policy-disabled centre can issue PVC without attendance gate while retaining all
  existing Decision 021 preflight checks.
- [ ] Policy periods allow one current revision; overlap/stale/self-approval reject,
  gap uses Decision 021 baseline and centre-local boundaries are deterministic.
- [ ] Short-stay decision never uses nationality, overseas origin, country or visa
  data and retains minimised structured review reason.
- [ ] Temporary recommendation hands off to Decision 022 without fake permanent row.
- [ ] Existing fold-and-sleeve golden PDF remains unchanged: front/back faces are
  adjacent on same side, centre seam/cut guidance remains usable, and folded card
  fits approved sleeve/lamination process.
- [ ] Supplied temporary-card layout is archived as layout-only golden fixture;
  permanent paper fixture proves photo replaces `TEMP CARD ONLY` panel and sevadar
  name replaces lower placeholder without changing geometry.
- [ ] Optional A4/A3 duplex golden PDFs match approved geometry; front/back
  registration, flip edges, crop marks and 100% scale are tested. Duplex output does
  not remove or silently replace fold-and-sleeve profile.
- [ ] Unsupported/uncalibrated profile cannot create final duplex output.
- [ ] Reported printer/driver/profile change revokes calibration before further
  output; new measured revision is required. UI does not claim automatic detection.
- [ ] Manual two-pass proof covers reinsertion face/orientation, multi-sheet order and
  partially filled final sheet.
- [ ] Duplex tests prove front/back pairing across multiple sheets, partially filled
  final sheet and exact card order; duplex is never selected as silent fallback.
- [ ] Batch partial/retry, permission, stale revision, concurrency, audit, checksum,
  retention and recovery tests pass.
- [ ] Batch creation rechecks policy, selector and attendance input revisions and
  creates no item when eligibility is stale.
- [ ] Browser test processes mixed request batch through print-result recording.

## Test First

- Synthetic policies: disabled; `>`, `>=`, `<`, `<=` day/session/duration thresholds;
  rolling timezone/DST boundaries; complete zero versus missing evidence; authorised
  PVC override; short-stay paper and provisional temporary outcomes.
- State-table tests for every request transition and denial.
- Golden PDF raster/geometry tests cover retained fold-and-sleeve baseline, optional
  duplex page size/side/flip transforms and manual two-pass; physical calibration
  evidence required separately.
- Browser tests for queue, explanation, mixed batch, blocked calibration and retry.

## Implementation Plan

1. Accept Decision 027; approve thresholds, permissions, media semantics and golden
   sheet geometry.
2. Add request/policy/evaluation/printer-profile schema and migration; consume Plan 08
   card keys and Plan 12 integrity handoff.
3. Add attendance evaluation and recommendation service with temporary-card handoff.
4. Add request queue, approvals and bounded batch operations.
5. Preserve A4 fold-and-sleeve transform. Add optional A4/A3 duplex and manual
   two-pass pure render transforms, calibration and instructions; Plan 08 orchestrates
   and persists generated outputs.
6. Add cost preview, physical evidence, browser and independent QA.

## Recovery

Disable request/duplex feature without deleting decisions or calibration history.
Failed output never changes print/card state. Restore reconciles request, policy,
profile and output hashes. Revert to approved simplex/BADGY adapter when duplex
profile fails; never silently alter geometry on existing output.

## Final Evidence

Approvals, policy/permission matrix, attendance snapshots, migrations, state tests,
golden and measured print geometry, cost versions, output digests, browser flow,
recovery and independent QA.
