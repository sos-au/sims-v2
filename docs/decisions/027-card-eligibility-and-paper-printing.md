# Decision 027: Card Eligibility and Paper Printing

Status: Accepted
Date: 2026-08-01
Owner: Lead developer
Approvers: Centre Operations, Card Operations, Product, Privacy, Security, Finance, QA
Related: Decisions 013, 021 and 022
Amends: Decision 021
Approval evidence: User approved Decision 027 on 2026-08-08. Decision 021 now
records the reciprocal amended-by link.

## Decision Requested

Amend accepted Decision 021 with centre-configurable physical card requests, optional
attendance eligibility for PVC, explicit paper/temporary alternatives and calibrated
A4/A3 duplex printing. Decision 021 remains unchanged until this decision is
accepted. Acceptance must add reciprocal `Amended by` backlink to Decision 021;
Spec 23 approval remains separate implementation gate.

**Not in this decision:** baseline operator downloads **Paper Print (PDF)** and
**Badgy Print (XLSX)** over Decision 021 batches. Those adapters are already
authorised by Accepted Decision 021 and Approved Spec 05 (Plan 08 Package 2b /
PAR-015). Legacy `idcard-generation` PDF code and the Badgy sample workbook are
evidence for that package, not grounds to Accept this decision.

## Current Problem

Some centres print PVC cards with BADGY at about AUD 1-1.50 per card. Operators
manually inspect attendance for each request and may print PVC for infrequent or
 short-stay sevadars who could use temporary or paper cards. Existing paper output
 places front/back together on one printed side; operator folds at the middle seam
 and puts card into a sleeve. Lamination may be used separately where centre process
 requires it. Duplex-capable printers could print aligned fronts/backs, then support
 full-sheet finishing and cutting without middle-seam folding.

## Decision

### Request and policy model

- `card_issue_policy`: centre, `[effective_from, effective_until)` centre-local date
  period, revision, allowed fulfilment media,
  PVC attendance-gate setting, Spec 07 attendance criterion, exception policy,
  short-stay review rule, estimated unit cost/currency and approvers.
- `id_card_request`: centre, exclusive typed subject target (`PERMANENT` with
  `sevadar_id`, or `TEMPORARY` with Plan 07 provisional-subject ID), request reason,
  requested medium, policy/revision, attendance snapshot/result, recommendation,
  review state, operator/approver, decision reason, optional temporary-assignment
  handoff ID and lifecycle.
- `printer_profile`: centre/workstation label, supported page sizes, simplex/duplex,
  duplex flip edge, printable margins, registration calibration, scale and approved
  template/output modes. It stores no network printer credentials.
- Request eligibility, batch rendering, physical print result and distribution are
  separate. Approval does not mark card printed; render does not mark print success.
- Current non-superseded policy periods for one centre cannot overlap. Activation
  atomically closes old period and opens successor; stale revision/overlap rejects.
  At most one policy applies on as-of date. Gap/no policy preserves Decision 021
  baseline and disables Decision 027 attendance/media enhancements.

Request states:

```text
REQUESTED -> EVALUATING -> ELIGIBLE | REVIEW_REQUIRED | NOT_ELIGIBLE
ELIGIBLE | REVIEW_REQUIRED | NOT_ELIGIBLE -> APPROVED_PVC | APPROVED_PAPER |
                                            TEMPORARY_HANDOFF | DEFERRED | REJECTED
APPROVED_PVC | APPROVED_PAPER -> BATCHED -> FULFILLED
TEMPORARY_HANDOFF -> FULFILLED | CLOSED_WITH_EXCEPTION
ELIGIBLE | REVIEW_REQUIRED | NOT_ELIGIBLE | DEFERRED -> EVALUATING
APPROVED_PVC | APPROVED_PAPER -> EVALUATING | CANCELLED
REQUESTED | EVALUATING | DEFERRED | TEMPORARY_HANDOFF -> CANCELLED
BATCHED -> CLOSED_WITH_EXCEPTION
```

Re-evaluation appends result under current policy/revisions; it never overwrites prior
result. `REVIEW_REQUIRED` or `NOT_ELIGIBLE` may become `APPROVED_PVC` only with
PVC-specific override permission and bounded reason. They may become approved paper
without attendance override when all non-attendance Decision 021 checks pass.
`NOT_ELIGIBLE` cannot become PVC through generic card-write permission.
Approved request may return to `EVALUATING` only before batching, preserving approval
history; cancellation before batching needs reason. Once batched, Decision 021 item
lifecycle governs retry/closure and request cannot silently re-evaluate.

Subject-kind guards are mandatory: `PERMANENT` may reach `APPROVED_PVC`,
`APPROVED_PAPER`, `DEFERRED` or `REJECTED`, but never `TEMPORARY_HANDOFF`;
`TEMPORARY` may reach `TEMPORARY_HANDOFF`, `DEFERRED` or `REJECTED`, but never a
permanent approval or Decision 021 batch.

`TEMPORARY_HANDOFF` is valid only for a Plan 07 provisional subject and completes
only when Decision 022 assignment is active and preprinted stock handover is attested,
or on-demand output has explicit `PRINT_CONFIRMED` plus handover. Assignment/render
success alone is not fulfilment. Failed/non-handed output remains retryable; explicit
exception closure revokes assignment and records why. It creates no permanent card.
Cancellation from `TEMPORARY_HANDOFF` is allowed before assignment activation. After
activation, cancel command must atomically revoke assignment and record no-handover;
otherwise use `CLOSED_WITH_EXCEPTION`. No terminal request may leave active bearer.
`BATCHED -> FULFILLED` requires linked Decision 021 card/distribution milestone
approved by centre policy, normally active card or confirmed handover. Failed or
excluded item stays retryable. `CLOSED_WITH_EXCEPTION` needs authorised reason and
must prove no active card was created for unresolved request.

### PVC attendance eligibility

- PVC attendance gate is centre-configurable and disabled by default. Enabling it
  requires policy owner, effective date and approved Spec 07 criterion.
- Criterion may use distinct attendance days, sessions or verified duration, with
  rolling period and exact threshold operator. Example `>= 6 attendance days` is
  configuration, not global rule.
- Evaluation freezes attendance selector version/input revisions and explains count,
  period, included/excluded evidence and exact failed rule. No per-profile manual
  report lookup is needed.
- Reversed/duplicate/provisional/unknown attendance follows Spec 07 policy. Missing
  evidence produces `REVIEW_REQUIRED`, not invented zero or automatic approval.
- Policy change does not rewrite prior decisions. Stale pending request re-evaluates
  under explicit current policy and preserves old result.

### Fulfilment recommendation

Supported media:

- `PVC_PERMANENT`: durable physical card under Decision 021.
- `PAPER_PERMANENT`: same approved permanent card identity/QR and explicit expiry,
  printed/laminated on paper under Decision 021 lifecycle.
- `TEMPORARY_CARD`: provisional bearer credential under Decision 022; not permanent
  ID card or proof of identity.

Below-threshold PVC request for known permanent profile defaults to paper or deferral
according to centre policy. Temporary-card handoff is available only for a
provisional subject under Decision 022. It does not silently issue PVC and does not
block valid attendance/check-in rights.

Short-stay decision uses expected operational need, intended departure/review date
and approved structured reason. Nationality, overseas origin, visa status or country
must not influence automatic or manual eligibility. Known permanent profile may
receive expiring paper card; unknown or provisional person uses Decision 022
temporary subject/card path. Temporary or paper choice remains visible and audited.

Estimated unit cost is informational and versioned by centre/media. Batch preview
shows estimated total and avoided PVC cost. Cost never overrides safety, access or
approved exception policy.

### Paper print modes

- `PAPER_SIMPLEX_FOLD`: existing paper A4 PDF mode. Front and back faces are paired
  next to each other on the same printed side, with centre seam/cut guidance. Operator
  folds at middle seam, then puts card into sleeve or laminates according to centre
  practice. This is a retained supported mode, not deprecated and not merely a
  fallback. Supplied sample PDF is evidence for this mode.
- `PAPER_DUPLEX_SHEET`: front grid on one side and registration-matched back grid on
  reverse, so finished card is already aligned without middle-seam folding. Supports
  approved A4 and A3 printer profiles. This is an additional optional profile, not a
  replacement for `PAPER_SIMPLEX_FOLD`.
- `PAPER_MANUAL_TWO_PASS`: separately calibrated front and back passes for a simplex
  printer, with explicit sheet reinsertion face/orientation and transformed back grid.
- Duplex output orders each front sheet with corresponding transformed back sheet.
  Transformation is versioned by page size, portrait/landscape, long/short-edge flip,
  rows/columns and printer calibration. No untested generic mirroring.
- Template defines physical card size, safe area, bleed, gutters, crop marks,
  printable margins, minimum DPI, colour settings and 100% scale requirement.
- First use and any printer/driver/profile change requires calibration sheet and
  measured front/back registration acceptance before live card output.
- Output instructions state page size, duplex mode, flip edge, tray/stock, 100% scale,
  lamination and cutting order. Duplex allows full-sheet lamination then cutting.
- Unsupported or uncalibrated duplex/manual-two-pass cannot generate final output.
  Operator chooses retained fold-and-sleeve profile or separately approved duplex/
  manual two-pass profile; no silent
  fallback that can misalign cards.
- PDF generation does not send to printer directly. Physical result remains explicit
  Decision 021 print attempt with item outcomes.

The supplied temporary-card PDF is layout evidence only, not permanent-card data.
The same fold-and-sleeve grid may serve permanent paper cards: permanent output
replaces the left `TEMP CARD ONLY` panel with approved photo and replaces lower
placeholder content with sevadar name, while preserving card code, QR, centre and
return-address geometry. Template data rules remain separate from paper geometry.

## Primary Operator Journey

1. Open `Card requests`; select centre and view requests with profile, attendance
   result, recommendation, missing requirements and last evaluation date.
2. Create request or bounded batch selection. System evaluates active policy in one
   server operation and returns eligible/review/not-eligible groups.
3. Review exceptions and short-stay cases. Choose PVC, permanent paper, temporary
   card handoff, defer or reject; record reason where required.
4. Approved permanent requests enter Decision 021 batch workspace. Temporary choice
   opens Decision 022 issue flow without making permanent card row.
5. Choose approved output/printer profile. Preview sheet geometry, card count, cost
   estimate and exclusions.
 6. Generate BADGY, retained simplex-fold, duplex or manual-two-pass PDF; print and
    record item results. Preview shows whether fold/seam, sleeve, lamination or
    duplex finishing applies.
7. Retry failures without changing successful item/card state. Distribution follows
   existing manifest lifecycle.

## Permissions and Audit

- Proposed permissions: `id_cards.request`, `id_cards.evaluate`, `id_cards.approve`,
  `id_cards.attendance_override`, `id_cards.render`, `id_cards.print_result` and
  `id_cards.policy.manage`, `id_cards.policy.approve`,
  `id_cards.printer_profile.manage` and
  `id_cards.calibration.approve`, each centre-scoped.
- Override is not inherited from ordinary request/render permission. Reason, policy,
  attendance evidence, approver and before/after decision are immutable.
- Policy activation and calibration approval need current revision, centre scope and
  immutable independent approver evidence. Add `id_cards.policy.approve`; policy
  editor cannot approve/activate own revision. Cross-centre, self, stale or overlap
  approval has no effect.
- Outputs and snapshots follow Decision 013 retention/checksum rules. Request record
  stores criterion/result count, expected departure/review date and structured reason,
  not raw attendance history, nationality, visa data or unrestricted free text.
  Request-record retention needs approved operational-record schedule before use.
  Audit/logs omit raw attendance histories and unnecessary visitor details.

## Alternatives Rejected

- Hard-code six attendances globally: rejected; centres and attendance units differ.
- Check attendance manually per request: rejected; slow and inconsistent.
- Automatically deny overseas visitors: rejected; origin does not prove duration or
  operational need.
- Treat paper and temporary cards as same: rejected; permanent paper card and
  provisional bearer credential have different identity/lifecycle meaning.
- Replace simplex-fold with duplex: rejected; many printers lack reliable duplex.
- Generate one duplex PDF for every printer: rejected; flip/margin registration
  differs and misalignment wastes stock.

## Open Approval Questions

- Approve centre policies, default disabled gate and allowed threshold units/windows.
- Approve who can override attendance and whether independent approval is required.
- Approve short-stay reason codes, review date and paper/temporary validity limits.
- Confirm paper permanent card lifecycle/expiry and whether same QR can later move to
  PVC replacement or needs replacement credential.
- Approve A4/A3 card dimensions, sheet grids, bleed, crop marks, registration
  tolerance, stock/lamination instructions and golden outputs.
- Approve cost source, update owner and whether estimates appear outside card admin.

## Migration Impact and Open Risks

- Existing cards and historical paper/PVC outputs retain Decision 021 state. Do not
  infer request eligibility retrospectively.
- Every centre starts with attendance gate disabled until approved policy activates;
  migration must not invent threshold from prior printing practice.
- Existing paper templates need explicit simplex-fold profile and golden geometry
  before use in new workspace.
- Product-supplied temporary-card PDF must be archived as versioned golden fixture
  with content digest before approval. It validates layout only; permanent-card
  fixture separately validates photo/name substitutions.
- Printer/driver/firmware change invalidates calibration until measured reapproval.
- Attendance corrections after approval can make evidence stale. Policy must define
  re-evaluation notices, but batch creation always atomically compares frozen policy,
  selector and attendance input revisions. Change returns request to `EVALUATING` or
  rejects batching; it never prints from stale eligibility or silently revokes an
  already active card.
- Paper permanent card to PVC replacement may affect QR/card credential lifecycle and
  remains blocked pending open approval answer.

## Acceptance Evidence

- Enabled/disabled centre policies and exact attendance boundaries produce expected
  request decisions from same Spec 07 fixture.
- Policy tests cover adjacent periods, overlap rejection, gaps, centre-local boundary,
  stale activation and independent approval/no self-approval.
- Operator sees count/reason in queue and can process bounded batch without opening
  each profile or attendance report.
- Below-threshold and short-stay flows choose paper/temporary/defer explicitly; no
  automatic or manual nationality/visa/country-based decision.
- Override needs dedicated permission/reason and leaves immutable evidence.
- A4/A3 duplex golden sheets align fronts/backs within approved tolerance for each
  printer profile and flip edge; uncalibrated profile rejects final generation.
- Manual two-pass tests cover sheet face/orientation, back transform, reinsertion,
  multi-sheet order and partially filled final sheet without front/back mismatch.
- Retained simplex-fold profile remains selectable and unchanged. Duplex sheets can
  laminate then cut without folding; sleeve/lamination choice remains centre-specific.
- Rendering/download never marks print success. Partial failure/retry remains
  item-level and idempotent.
- Batch creation rejects changed policy/attendance revisions and re-evaluates before
  any batch item or output effect.
- Approved-before-batch requests can re-evaluate/cancel with history; batched requests
  cannot. Temporary fulfilment tests require print/stock handover and revoke assignment
  on exception closure.
- `TEMPORARY_HANDOFF -> CANCELLED` after activation atomically revokes bearer and
  records no-handover; failed revoke rolls back cancellation and leaves request open.
- Cost estimate is reproducible from policy version and never changes eligibility.
