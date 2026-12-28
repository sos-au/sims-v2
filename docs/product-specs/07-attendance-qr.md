# Attendance, QR Check-in and Sangat Headcounts

Status: Approved
Approval evidence: User approved Spec 07 on 2026-08-01 with Decision 022; current defaults remain in force pending implementation evidence.
Primary scope label: parity/enhancement
Target phase: v1 parity

## Outcome

Staff record sevadar attendance via manual or QR. Operators record centre-specific Sangat headcounts with clear dates, validation, reports.

## Implementation Status

- Done today: attendance rows have `MANUAL`, `QR`, `LEGACY` source values, operator identity, centre checks.
- Specified, not built: immutable card/manual/import provenance, event-vs-entry timestamps, retrospective RBAC windows, operator concentration reporting, in-SIMS intake reconciliation.
- Known gap: attendance code stores centre-local naive timestamps. Cannot prove millisecond precision means card scanning.
- Product-reported Melbourne v1 pilot uses dummy permanent-looking profiles and fake
  temporary artwork; no canonical v2 temporary-subject/card runtime exists.

## Scope

- Manual check-in/out, backdated correction.
- QR resolution, confirmation, check-in/out, blocked/inactive states, legacy token support.
- Token generation, reset, history, revocation, recovery.
- QR reset/revert controls with explicit actor, reason, previous/current token state, recovery window.
- Parent-managed satellite profile lookup for authorised operators. Hosted
  multi-centre lookup is deferred but preserves the same parent/child semantics;
  local deployments support one parent-centre subtree and reject unrelated centres.
- Attendance linked to explicit subject: permanent sevadar or temporary attendance subject, nullable seva/area context.
- Immutable server-owned attendance capture method: `CARD_SCAN` ("ID Card/QR Code"), `MANUAL_ENTRY` ("Manual attendance"), `IMPORT` ("CSV import"), `LEGACY_INITIAL` ("Legacy - initial migration"). v1 stored no method, so the v1 migration reads how each row was made: a start time with fractional seconds is `CARD_SCAN` (v1 QR check-in); a row created by a user inside one of that user's v1 import runs (`configmgmt_dataimport`, created to updated) is `IMPORT`; a row created by `initial_migration` (v1's own load script) is `LEGACY_INITIAL`; every other row is `MANUAL_ENTRY`. v1 rows keep `source = LEGACY`. Classification confidence may be `CONFIRMED`, `LIKELY`, `UNKNOWN`. `UNKNOWN` not capture method. Historical classification confidence may be `CONFIRMED`, `LIKELY`, `UNKNOWN`. `UNKNOWN` never silently promoted to confirmed provenance.
- Card/token reference for scans, import-batch reference for imports, actor identity for manual entries.
- Attendance reports expose subject kind (`PERMANENT` or `TEMPORARY`) and assurance separately from capture method. Provisional attendance not counted as confirmed person identity until reviewed.
- Separate event time from entry time so retrospective behaviour measurable.
- Import external attendance into immutable in-SIMS staging rows before matching or publication. Source error CSVs are views, not working records.
- Explainable fuzzy candidate suggestions with explicit operator decisions, durable unresolved outcomes.
- Temporary attendance subjects and temporary card assignments for gate use before person has permanent profile or card.
- First-class `Issue temporary card` command can atomically create provisional subject,
  bind stock/on-demand card and optionally check in, with unknown identity fields null.
- Bulk roll-call for approved cohorts.
- Reusable attendance-criteria selector for authorised reports, contact audiences
  and card eligibility; each policy declares count unit, window and provenance.
- Fixed-zone Sangat attendance headcounts, with configurable zones deferred.
- Sangat attendance entry selects an explicit operational centre from the
  operator's authorised parent/satellite scope. The backend persists that centre
  on one attendance record per centre and date; client selection never widens
  access.
- Sevadar profile and operational-placement records retain explicit centre links so
  parent operators can maintain satellite records without changing home ownership.
- Optional attendance restrictions: kiosk/device/IP/rotating QR, subject to privacy review.

## Invariants

- Attendance event time stored as UTC instant plus centre-local business date where needed.
- One active attendance session per permanent or temporary subject/session policy. Temporary card assignment concurrency checked atomically.
- Duplicate check-in/out idempotent, creates no extra rows.
- Inactive/blocked sevadar cannot check in.
- Certificate-gated check-in enforced by same service for manual and QR paths when centre policy enables it.
- Temporary-card policy explicitly defines whether certificate gates permit, block or defer provisional attendance. Temporary possession never grants unrelated access.
- QR token opaque, revocable, never exposes internal IDs.
- Historical attendance append-only or corrected through explicit reversal.
- Capture method assigned by server endpoint/importer. Client request cannot claim it.
- `CARD_SCAN` requires server validation of active card/token or active temporary-card assignment. Unvalidated code cannot be recorded as scan.
- Legacy timestamp precision may help classify historical rows, but not definitive provenance when evidence ambiguous.
- First name plus mobile never an identity key. Names, phones, emails, nicknames are candidate signals only.
- Temporary card possession is provisional attendance evidence, not person identity or permission for unrelated operations.
- Dummy names, mobiles, emails or uploaded fake profile photos must not satisfy
  temporary-subject or card rendering requirements.
- Imported rows, match candidates, reconciliation decisions stay queryable after publication/correction/rejection/linking only within Decision 022 retention. Named legal hold may preserve covered data. Normal/absolute deadlines purge every raw/normalised/candidate/source/cache/export/backup copy and dataset key, leaving redacted event/decision/audit integrity only.
- Attendance events have stable source/event correlation and subject-link history. Gate attendance and later intake reconciliation cannot count same event twice.
- Subject-link projections preserve one event count while showing original provisional subject, current linked subject, any reversal/correction.
- Manual entry beyond configured retrospective window requires explicit permission, reason, audit event.
- Zone counts non-negative, obey configured totals/validation rules.
- Sangat attendance is unique per centre and date and records no event;
  parent-entered satellite data remains linked to the satellite centre in the
  parent deployment.
- Parent-centre inherited scope is default for active satellites, explicit deny or
  narrower scope overrides it, and satellite-only scope never reaches its parent.
- Attendance criteria start from explicit base cohort, not attendance rows. People
  with zero qualifying attendance remain evaluable and return count zero.
- Criteria declare one count unit: distinct centre-local attendance days, distinct
  sessions, or verified duration. UI must not label person-days as sessions.
- Criteria declare as-of date/timezone, inclusive start and exclusive end, threshold
  operator/value, event/team filters, accepted capture methods/confidence and
  temporary-subject treatment. A rolling month window uses calendar arithmetic in
  centre timezone, not fixed 30-day multiplication.
- Reversed/duplicate attendance never counts. Corrected replacement counts once at
  authoritative event time. Recorded time is provenance, not window membership.
- No global attendance threshold exists. Each consuming versioned policy records its
  selector version and frozen result/input revisions for later explanation.

## UX

- Scan -> resolve -> confirm -> result with clear blocked/expired/inactive states.
- Large touch targets, kiosk mode for centre operators.
- Manual fallback always available to authorised staff.
- Date and timezone labels explicit.
- Criteria builder says `attendance days`, `sessions` or `hours` exactly, previews
  date boundaries and shows why each subject qualifies, fails or needs review.
- Manual-entry form shows event date, entry date, capture method, required reason when outside normal retrospective window.
- Bulk roll-call supports select-all, absent/present correction, audit summary.
- Sangat uses fixed zones per centre; configurable zones are deferred.
- Attendance entry shows a required searchable centre selector for the effective
  parent/satellite scope.
- Import inbox shows raw values beside normalised values, ranked candidates, explainable signals, previous decisions, one-click accept/reject/defer/link actions.
- Temporary-card attendance recordable at gate before intake form reconciled, with clear provisional status.
- Gate workspace searches existing people/temporary subjects, then offers one reviewed
  issue-and-check-in action. It shows due-return and unresolved-promotion queues.
- Temporary card preview comes from approved template asset and safe display code;
  no operator upload of "Temp Card Only" profile image.

## Acceptance

- [ ] Existing printed QR cards resolve without unnecessary reissue or approved retirement plan.
- [ ] QR reset and accidental-reset recovery tested.
- [ ] Manual, QR, backdated records share one authoritative service.
- [ ] Duplicate, concurrent, stale-token cases safe.
- [ ] Versioned truth table covers permanent/temporary subject, checked-in/out state,
  manual/QR/import path, duplicate/concurrent request, blocked/inactive and
  certificate-gate outcomes. Each case asserts response, event/reversal row effects
  and final active-session count.
- [ ] Cross-centre and unauthorised scan attempts leak no profile data.
- [ ] Parent/satellite check-in and data-entry scope returns only policy-approved
  fields and records centre/operator context. Hosted multi-centre behaviour later
  reuses this policy.
- [ ] Sangat entry permits an authorised parent operator to select a satellite,
  persists the selected centre and rejects unrelated or satellite-to-parent access.
- [ ] Local deployment cannot use hosted cross-centre visibility accidentally.
- [ ] Manual and QR check-in enforce identical configurable certificate gates.
- [ ] Attendance provenance distinguishes card scan, manual entry, import without relying on timestamp precision, including explicit `UNKNOWN` legacy classification.
- [ ] Card scans require and link to validated active card/token or temporary-card assignment. All unvalidated codes rejected.
- [ ] Imports link to import batch, preserve source evidence.
- [ ] Historical intake rows stay in SIMS with source values, normalised search values, validation results, candidate suggestions, reconciliation decisions.
- [ ] Operators preview and bulk-assign selected historical attendance rows to confirmed sevadar or temporary subject using atomic chunks of max 250 rows/2 MiB/60 seconds. Whole job non-atomic. Durable partial outcomes, fenced lease resume/cancellation/replay, audited reversal preserve applied chunks. Conflicts, ambiguous rows, skipped records stay individually reviewable.
- [ ] Fuzzy matching never silently attaches attendance row. Operators can accept, choose another candidate, mark not-a-match or defer.
- [ ] Bulk candidate acceptance uses versioned calibrated threshold, blocks competing candidates within ambiguity margin, records its precision evidence.
- [ ] Temporary card code resolves attendance only through server-validated active assignment. Its subject may stay provisional without requiring fabricated permanent sevadar profile.
- [ ] Issue-and-check-in is atomic/idempotent: subject, card assignment and attendance
  all commit once or none commit; issue-only remains explicit separate action.
- [ ] Issue-only atomically commits subject + card assignment once or none, with same
  payload-bound replay/stale-card guarantees as issue-and-check-in.
- [ ] Unknown name/mobile/photo remain null/unknown and template still renders a
  polished temporary card without dummy email or permanent profile/card row.
- [ ] On-demand output records generation and explicit print outcome; failed print
  retries same assignment and never marks handover or creates duplicate subject.
- [ ] Temporary references opaque, issuer/centre/assignment scoped, expiring, rate-limited, replay-safe. Concurrent assignment attempts deterministic.
- [ ] Permanent and temporary subjects share one attendance service with explicit subject kind, assurance, assignment/session uniqueness, centre scope. Reports do not double-count provisional and linked identities.
- [ ] Later linking/promoting provisional subject preserves source rows, attendance, card assignment, audit history.
- [ ] Link-existing, promote-new and merge-duplicate paths run duplicate/centre/card
  conflict checks and preserve one canonical attendance count with original evidence.
- [ ] Retention tests prove Decision 022 batch closure, named holds, complete copy/key purge, delayed/missing source timestamps, normal deadline, earliest-source-collection +24-month absolute deletion.
- [ ] Manual entries link to operator, reason, entry timestamp.
- [ ] Reports identify repeated manual attendance by sevadar, centre, operator without treating metric as automatic misconduct proof.
- [ ] Retrospective windows configurable by centre/role. Entries beyond window require elevated permission and audit reason.
- [ ] Service rejects future dates, invalid end times, contradictory attendance states.
- [ ] Sangat headcount v1 fields preserved, flexible zones supported.
- [ ] Attendance export bounded, filtered, centre-authorised.
- [ ] Reusable criteria tests cover zero attendance, exact threshold boundary,
  distinct-day versus session count, rolling calendar window, timezone/DST,
  reversal/correction, provisional subjects and late import.
- [ ] Contact audience and card eligibility given same policy/version/input snapshot
  receive same attendance outcome; frontend labels cannot redefine count semantics.
- [ ] Gate attendance and later intake publication deduplicate through stable event correlation. Matching intake evidence attaches to existing validated gate event instead of creating second row. Subject-link corrections stay audited.
- [ ] Corrected source rows use explicit revisions and supersession, not duplicate publication or silent overwrite.

## Plan

1. Define token and attendance state machines.
2. Define parent/satellite inherited lookup, selected-centre entry and local
   isolation policy; reuse the same semantics for hosted activation.
3. Define provenance model and server-owned capture-method transitions.
4. Add QR resolver, reset/revert and confirmation routes.
5. Add token history and legacy compatibility.
6. Add certificate-gate evaluation to authoritative check-in service.
7. Add retrospective-window policy, reason codes, operator reporting.
8. Add flexible headcount/zone model, centre-linked schema and selected-centre UI.
9. Add bulk roll-call and reporting selectors.
10. Add immutable intake staging, candidate scoring, reconciliation workspace.
11. Add temporary subject/card assignment and later promotion/link workflow.
11a. Add gate-first search, atomic issue-only/issue-and-check-in and generated
     temporary-card template; prohibit dummy permanent profile fields/media.
12. Define temporary/permanent attendance subjects, assignment/session constraints, certificate-gate policy.
13. Classify legacy rows with confidence/evidence, including `UNKNOWN`, quarantine ambiguous cases.
14. Add stable event correlation and publication deduplication.
15. Define exhaustive check-in/check-out truth table before service implementation.
16. Test timestamps, provenance, policy limits, race conditions, revocation, centre visibility, audit.
17. Add versioned reusable attendance-criteria selector and golden fixtures before
    contact-audience or card-eligibility consumers implement their own filters.
