# In-App Tasks, Notifications and Digital Forms

Status: Draft
Owner: Lead developer
Approvers: Product, Centre Operations, Privacy, Security, QA
Last reviewed: 2026-08-01
Primary scope label: enhancement
Domain labels: alerts, tasks, documents, certificates, compliance
Target phase: After authoritative profile/document/assignment selectors

## Outcome

Authorised centre operators see one actionable inbox for due and overdue profile,
document and certificate work. Rules are explainable, centre-configurable and
evaluated offline. External email through Azure Communication Services (ACS) or
Amazon Simple Email Service (SES) remains future adapter work and does not block
initial in-app task release.

## Authority

- Decision 003 permits retained v2 enhancements but does not define task semantics.
- Specs 03/04 own person/age/guardian data. Spec 05 owns document/certificate
  metadata. Spec 06 owns effective team/compliance context. Spec 10 owns oversight
  reports, not task state. Spec 12 owns audit evidence.
- Plan 23 owns task rule/evaluation/inbox implementation. Digital forms and external
  delivery need later approved packages; in-app task foundation does not depend on
  them.
- Spec remains Draft. Stable document/certificate codes, source metadata and open
  age/privacy decisions block approval.

## Implementation Status

- Implemented today: centre-scoped document/certificate catalogues (including
  optional stable `certificate_type.code`, with WWCC backfilled), request-time
  certificate expiry badges, birth-year warnings, Spec 10 compliance report /
  live dashboard WWCC+induction summary (report authority — not task inbox).
- Not implemented: rule/category model, recurring evaluator, task occurrence, inbox,
  ownership, acknowledgement, resolution, escalation, provider delivery or forms.
- Known defects: under-age guardian warning is frontend-only; profile badge still
  uses a fixed 30-day threshold (compliance report lead days are configurable).

## Scope

### Initial in-app release

- Versioned centre rule/category definitions with stable codes and typed parameters.
- Persisted actionable task occurrences and centre/user queues.
- Offline recurring evaluation, startup catch-up, idempotency and stale-rule handling.
- Claim, acknowledge, resolve, dismiss/suppress, supersede, reopen and escalate.
- Explainable evidence summary and links to authoritative profile/team/document data.
- Oversight counts/report handoff without making report row task authority.
- Initial rule kinds:
  - certificate expiry/expired, including WWCC lead windows;
  - document/form requirement review when age band or requirement version changes;
  - missing guardian/indemnity evidence where approved centre policy requires it;
  - assignment-scoped compliance using stable team tag such as `CHILD_CONTACT`.

### Deferred

- ACS/SES email, SMS, push or webhook delivery adapters.
- Provider credentials, sender verification, bounce/complaint/unsubscribe processing.
- Digital form definitions/submissions and replacement of uploaded evidence.
- Automatic legal/safety/eligibility decision or check-in bypass.

## Report Versus Task Boundary

- **Report:** recomputed authorised read model; filter/export; no owner, due date,
  acknowledgement, resolution or escalation state.
- **Task:** persisted occurrence from one rule version/subject/context/due boundary;
  has owner/queue, lifecycle, evidence revision and history.
- Report may list tasks or source conditions but cannot close/reassign them. Task may
  link to source report/profile but copied rows do not become authority.

## Rule Contract

`alert_rule` records centre, stable category/rule code, typed condition kind,
allowlisted parameters, effective `[from, until)` centre-local dates, severity,
lead-time windows, recurrence/suppression policy, recipient queue/permission, owner,
revision and approval.

- No arbitrary SQL, Python or expression strings.
- Rule references source-owned document/certificate requirement and state revisions.
  It may define task lead/recipient/escalation but must not redefine whether evidence
  is required, valid, verified, waived, expired or revoked; Spec 05 remains authority.
- Current non-superseded periods for same centre/rule code cannot overlap. Activation
  compare-and-swaps revision and records independent approver where policy requires.
- Rule evaluation uses source stable IDs/codes and explicit as-of date. Editable names
  such as "Family Area" or "WWCC" are labels, never matching keys.
- Authorised read with missing/indeterminate source is `UNKNOWN`/`REVIEW_REQUIRED`,
  not compliant. Permission/scope denial is partition health failure and creates no
  person-level task or existence signal.
- Lead times are ordered non-negative centre-local calendar periods. Multiple windows
  for same subject/rule update one occurrence/escalation history rather than spam.
- Rule version change re-evaluates open occurrences. Old occurrence is resolved,
  superseded or retained by explicit migration; never silently rewritten.
- Rule expiry/deactivation creates no new occurrences. Existing non-terminal
  occurrence becomes `SUPERSEDED` with rule-expired reason unless approved successor
  maps it; this does not claim source requirement resolved.
- Rule deactivation/supersession takes precedence over suppression expiry; suppressed
  occurrence becomes `SUPERSEDED` and cannot reopen under inactive rule.

## Task Lifecycle

Occurrence key includes rule/version lineage, centre, subject, context and due
boundary. States:

```text
OPEN -> ACKNOWLEDGED -> IN_PROGRESS -> RESOLVED
OPEN | ACKNOWLEDGED | IN_PROGRESS -> DISMISSED | SUPPRESSED | SUPERSEDED
RESOLVED | DISMISSED -> REOPENED -> OPEN
SUPPRESSED -> REOPENED -> OPEN
SUPPRESSED -> SUPERSEDED
```

- `ACKNOWLEDGED` means seen, not fixed. Claim/owner is separate from state.
- Resolution records source evidence revision and reason. Evaluator may auto-resolve
  only when authoritative condition is no longer true and rule permits it.
- Dismiss/suppress requires bounded reason, permission, scope and optional expiry.
  Suppression expiry re-evaluates; it does not restore stale copied evidence.
- Escalation changes severity/queue or due state according to rule; it does not email
  until provider adapter approved.
- Source correction can reopen or supersede occurrence. History append-only.
- Role/user removal or loss of required centre/field permission returns claimed task
  to centre queue at next synchronous authorisation/evaluation check; task cannot stay
  owned by actor who can no longer access source.
- Every claim, acknowledge, progress, resolve, dismiss, suppress and reopen command
  carries expected task/owner/source revisions plus payload-bound idempotency key.
  Service locks/rechecks task and access, appends one history event, then commits state/
  owner atomically. Exact replay returns same event/result; changed replay or stale
  writer rejects. Concurrent claim has one winner and cannot overwrite newer resolve.

## Initial Rule Semantics

### WWCC/certificate expiry

- Certificate type needs stable semantic code, expiry, verification/revocation state
  and centre policy. Display-name matching forbidden.
- Rule can target all holders or only people with effective assignment to team tagged
  `CHILD_CONTACT`. Tag comes from Spec 06, never team-name inference.
- Rule declares assignment-context date basis: `EVALUATION_DATE` or
  `CERTIFICATE_EXPIRY_DATE`. Selector evaluates assignment and tag on that exact
  centre-local date and records basis/date; UI displays it. Default is evaluation
  date. Lead-window date is never implicit context.
- Centre configures lead windows, for example 60 and 30 days, recipient queue and
  overdue escalation. Expired/revoked evidence remains distinct.

### Age/form/indemnity review

- Current canonical `birth_year` supports "turns threshold age during this calendar
  year" review, not exact birthday. Task shows annual-window basis.
- Exact birthday due date returns `UNKNOWN` unless separately approved full date of
  birth exists. Do not default to 1 January or midpoint.
- Rule references stable required-document/form type and required version. New form
  version supersedes future requirement but retains old signed submission history.
- Guardian/indemnity rule needs explicit approved guardian relationship/evidence.
  Parent contact alone is not silently treated as legal guardian.
- Digital completion remains deferred. Initial task links operator to approved upload/
  review workflow and records resulting source revision.

## Recipients and Permissions

- Proposed permissions: `alerts.read`, `alerts.claim`, `alerts.resolve`,
  `alerts.suppress`, `alerts.configure` and `alerts.approve`, centre-scoped.
- `alerts.read`: view permitted task/source summary. `alerts.claim`: claim/unclaim and
  acknowledge. `alerts.resolve`: move in progress, resolve and reopen.
  `alerts.suppress`: dismiss/suppress with reason/expiry. `alerts.configure`: draft
  rule. `alerts.approve`: activate/supersede rule; self-approval denied where policy
  requires independence.
- Rule chooses centre queue and required permission, not hard-coded role name.
- User sees tasks only within current site/field access. Assignment to user never
  widens profile/document access.
- Sensitive evidence stays in source module; inbox shows minimum status/reason and
  permission-checked link.
- Task record stores source IDs/revisions/hashes, category, due/state and bounded
  reason codes, not copied WWCC number, birth data, guardian details or document
  contents. Task/history retention, legal hold and purge/anonymisation need approved
  schedule before activation. Purge removes direct subject link when no longer
  required while preserving redacted audit integrity; append-only does not mean
  indefinite personal-data retention.

## Offline Evaluation

- Local evaluator requires no network/provider. One lease/fence per centre/rule
  partition prevents duplicate runs across restart/concurrency.
- Evaluate at configured centre-local time using authoritative timezone. Store UTC
  run instants plus centre-local as-of date and rule/input revisions.
- Unique successful run exists per centre/rule partition/local as-of date/rule
  revision/source generation. Same-day rule/source revision creates successor run and
  supersedes prior current evaluation; exact tuple replay is idempotent. If local
  scheduled time falls in DST gap, run at first valid instant that date; in repeated
  fold, first occurrence wins and second replays same date key. Lease/fence expiry and
  duration use UTC, not wall-clock local time.
- Startup after downtime performs bounded current-state catch-up, not one notification
  per missed day. Gap beyond approved catch-up bound creates visible support state and
  requires full evaluation.
- Occurrence upsert is idempotent by key. Crash before/after each chunk, lease expiry,
  higher-fence takeover and exact replay cannot duplicate task/history.
- Evaluation/input sizes, chunks, duration, retries and terminal failure are bounded.
  Failure appears in admin health and keeps last successful task state visible/stale.

## UX

- Top-bar indicator links to `Tasks`; no fabricated count.
- Default inbox groups overdue, due soon, review required and evaluator problems.
- Filters: centre, category, severity, due window, team/compliance context, owner and
  state. Result count/pagination bounded.
- Task row says why, due basis, source last evaluated, owner and next action. Plain
  language; no rule codes without labels.
- Bulk claim/acknowledge allowed. Bulk resolve only when source evidence/reason valid
  per item; mixed results reported.
- Empty, stale, failed-evaluation, denied-source, loading and retry states explicit.
- Status never colour-only; keyboard/mobile workflows meet WCAG 2.2 AA.

## Acceptance

- [ ] Rule periods/version/approval enforce centre scope, no overlap and typed
  allowlisted parameters; arbitrary expression rejected.
- [ ] WWCC example uses stable certificate code, configurable lead times and effective
  `CHILD_CONTACT` assignment tag; rename has no rule effect.
- [ ] Birth-year age rule creates annual review without claiming birthday; exact-date
  rule with no approved DOB creates review/unknown, not guessed due date.
- [ ] Guardian/indemnity requirement distinguishes missing, present, expired/
  superseded, waived and unknown evidence according to policy.
- [ ] Task state tests cover claim, acknowledgement, resolution, dismissal,
  suppression expiry, supersession, reopen, escalation and role removal.
- [ ] Human mutation race/replay tests prove one claim winner, stale resolve/suppress
  rejection, exact idempotent replay and one history event per successful command.
- [ ] Report/task boundary prevents report export/import from mutating task lifecycle.
- [ ] Offline startup catch-up, lease/fence, chunk crash, replay and evaluator failure
  produce no duplicate occurrences or hidden stale state.
- [ ] Cross-centre/field-denied users cannot infer task subject or source evidence.
- [ ] Activation rejects missing task-record retention schedule. Purge/legal-hold
  tests remove direct subject links at deadline, preserve redacted audit integrity and
  prevent suppressed/resolved history becoming indefinite sensitive storage.
- [ ] In-app task release passes without ACS/SES configuration or internet.
- [ ] Dashboard has no static operational alerts; count comes from authorised task API.
- [ ] Browser evidence covers WWCC queue, age/form review, claim, resolve, stale source
  and mobile/keyboard accessibility.

## Test First

- Synthetic fixtures: certificate valid/60-day/30-day/expired/revoked, child-contact
  and untagged teams, birth-year threshold, unknown DOB, guardian evidence versions,
  rule overlap, role removal and two centres.
- First failing state/evaluator tests precede schema/service implementation.
- API tests cover Pydantic rules, permissions, stale revisions and bulk partial result.
- Runtime tests stop/restart local app across due boundary and prove one occurrence.
- No provider integration test in initial release; adapters need separate decision.

## Implementation Plan

1. Approve source metadata/stable codes, age/guardian semantics and this spec.
2. Approve Plan 23; capture static-dashboard and request-time-only baselines.
3. Add rule, occurrence, assignment, run and history schema with Plan 12 handoff.
4. Add typed evaluators and bounded offline runner.
5. Add centre queue/task API, permissions, top-bar count and inbox UX.
6. Add oversight reports, fixtures, browser/restart evidence and independent QA.
7. Plan digital forms separately. Add ACS/SES only after provider/security decision.

## Recovery

Disable evaluator while keeping source data and last task state. Rebuild derived open
tasks from rule/source revisions into successor run; never delete history in place.
Failed migration restores verified backup. Rule rollback creates superseding version.
Provider outage cannot affect in-app evaluator because providers are absent initially.

## Final Evidence

Approved rules/source metadata, migrations, state/evaluator tests, restart/catch-up
evidence, permission matrix, dashboard replacement, browser accessibility,
independent QA, skipped checks and residual risks.
