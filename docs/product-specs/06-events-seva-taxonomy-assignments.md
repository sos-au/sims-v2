# Events, Seva Taxonomy, Team Staffing and Assignments

Status: Approved
Owner: Lead developer
Approvers: Seva Management, Centre Operations, Product, Architecture, QA
Last reviewed: 2026-08-11
Approval evidence: User approved Spec 06 on 2026-08-01 under Decision 019; current
defaults remain in force pending implementation evidence. User approved Decision 029
demand slice (Authority split, Terms, Contracts, demand UX) on 2026-08-03 for v1
parity / Plan 25; user approved `/allocation` demand surface (create/edit/soft-delete,
Category/Area/Sub-area columns, separate from report) on 2026-08-03. Decision 025
team-wise content remains Review and out of this approval. Acceptance checkboxes
stay unchecked until implementation evidence.
Primary scope label: parity/enhancement
Domain labels: events, seva taxonomy, team staffing, assignments, vacancies,
seva demand
Target phase: v1 parity
Authority: `decisions/003-v1-parity-and-v2-enhancements.md`,
`decisions/012-centre-topology-and-gated-check-in.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/019-schema-foundation-before-production.md`,
`decisions/025-team-wise-seva-allocation.md`,
`decisions/028-retire-availability.md`,
`decisions/029-seva-demand-and-allocation-report.md`,
`decisions/030-default-assignable-seva-area-leaf.md`

Retirement amendment: Decision 028 is `Accepted`; current approved assignment
contract stays in force until AV-02-02 `RETIREMENT_ACTIVE`. After that handoff,
availability is not an assignment filter.

## Outcome

Operators maintain each team's expected posts and move, replace, start or end seva
without leaving stale current records, hiding vacancies or creating inconsistent
centre/event/team relationships. Separately, planners persist planned seva headcount
(`seva_demand`) per event and leaf area under Decision 029; Spec 10 consumes that
source for the allocation-gap report.

## Authority

- v1 parity keeps events, seva taxonomy, assignments and allocation/demand planning.
- Current v2 has person-first assignment create/edit/finish and hierarchical seva
areas, but no staffing requirement, vacancy or atomic move/replace workflow.
- Two governing models coexist and must not be conflated:
  - **Decision 025 (Review):** team-wise staffing requirements by role, vacancies,
  allocation board and atomic transitions. Blocks Plan 02 team-wise packages until
  Accepted.
  - **Decision 029 (Accepted):** `seva_demand` headcount per event + leaf area and
  live ACTIVE assignment count (v1 parity). Authorises Plan 25 demand writes in this
  spec and Spec 10 report/export consume. Decision 030 governs default assignable
  leaves under areas.
- Owning plans: Plan 02 for team-wise workflow/domain migration and Plan 12 for
owner-approved final integrity constraints; Plan 25 for `seva_demand` CRUD.
Spec 10 / Plans 04/08/25 consume the Decision 029 allocation-gap read model
without owning demand writes. Tour capacity stays Spec 21 / Plan 13.
- Open approval questions remain in Decision 025 only. Decision 029 has no open
product questions for the demand slice below.

## Implementation Status

- Implemented today: assignment role, optional start/end dates, `ACTIVE`, `INACTIVE`
and `CLOSED` status; profile history; separate edit and finish actions; profile
Add/Edit seva requires an **explicit Event**, then Category → Area → Sub-area
filtered by that event's type (`POST /sevadars/{id}/seva` body includes
`event_id` — no auto-select of the first matching centre event by name).
- Specified but not implemented (Decision 025 / blocked on Accept): team staffing
requirements, derived vacancies, allocation issues, team board, atomic transitions
and correction revisions.
- Implemented on Plan 25 branch (Decision 029 / 030): `seva_demand` schema and
centre-scoped demand CRUD; Spec 10 allocation-gap report and CSV; default
assignable leaves under areas. Acceptance checkboxes stay open until evidence pack.
- Known gaps (Decision 025 team-wise still blocked): create always sets `ACTIVE`;
update mutates area, role, dates and status independently; no overlap,
requirement or vacancy enforcement; multiple active assignments can be hidden
behind one "current seva" display; runtime routes use `sevadar.read/write` while
target access contract uses `seva.read/write`; profile edit does not change
`event_id` (event is display-only; area changes stay within the existing event
type).



## Scope

- Event type and event CRUD with centre/date/status.
- Category -> area -> assignable team taxonomy.
- Effective-dated team staffing requirements by role and required count
(Decision 025).
- Effective-dated team compliance tags, such as `CHILD_CONTACT`, assigned through
approved centre policy rather than inferred from editable team names.
- Team-wise allocation board for `Fill vacancy`, `Replace`, `Move` and `End`
(Decision 025).
- Seva assignment with sevadar, team, role, inclusive dates, service-managed status
and mandatory explicit Event context.
- Derived vacancy/over-allocation and owned unresolved allocation issues
(Decision 025).
- Member/sevadar eligibility, certificate requirements and assignment conflicts.
- Assignment history, correction/reversal and bulk transition preview.
- Planned seva headcount (`seva_demand`) per event and leaf seva area
(Decision 029); write/source ownership in this spec; report/export in Spec 10 /
Plan 25. Decision 025 staffing requirements remain a separate Review-gated model.
- Tour selection/capacity remains Spec 21. Published Tour and rotation handoffs use
this spec's ordinary-assignment transition boundary.
- Out of Decision 029 slice: Supply entity, inventory, Tour EOI publish, rotation
final sheets, XLSX beyond Spec 10 CSV, and any demand path that creates or rewrites
`seva` assignments.



## Terms

- **Allocation context:** explicit Event; its centre and event type constrain teams,
requirements and assignments.
- **Team:** assignable leaf seva taxonomy value matching allocation event type
  (Decision 029: depth-2 leaf; default same-named leaf auto-created under a new
  area).
- **Post:** expected role in a team. `2IC` displays canonical Assistant Coordinator.
`3IC` is an optional role enabled by team/event configuration and is not required
by default.
- **Staffing requirement:** effective-dated required count and over-allocation policy
for team/role (Decision 025). Not the same entity as `seva_demand`.
- **Occupancy:** current non-deleted/non-quarantined/non-superseded `ACTIVE` or
`CLOSED` assignment with non-null start, valid on selected as-of date
(Decision 025 board).
- **Vacancy:** positive difference between required count and occupancy
(Decision 025).
- **Allocation issue:** owned follow-up for an explicitly unresolved vacancy; never
replacement for requirement or vacancy (Decision 025).
- **Seva demand (**`seva_demand`**):** planned headcount for one event and one assignable
leaf `seva_area_id` (Decision 029 / 030). `required_count` ≥ 0 (zero allowed); optional
notes ≤ 255; soft-deleted via `deleted_at`. Role is not a demand dimension.
- **Allocated (Decision 029):** count of distinct `sevadar_id` on non-deleted `seva`
for the same event and leaf area with `status=ACTIVE`. `INACTIVE`/`CLOSED` never
count. Never stored on `seva_demand`.



## Contracts



### Source of truth and centre scope

- Staffing requirements define expected posts. Assignments define actual occupancy.
Frontend roster state and saved report rows are derived views.
- Allocation context is explicit Event ID. Routine writes must not auto-select first
active Event by name. Event must be active and effective date must fall within its
optional inclusive start/end dates; null boundary is open-ended. Event, centre,
event type, team, requirement and assignment relationships agree. Related IDs are
checked against selected centre and permitted parent/
satellite scope at API and service boundaries.
- Only selectable leaf taxonomy values can become teams. Deactivated values remain
readable in history but reject new requirements and assignments.
- Decision 029: depth-2 is the assignable leaf. Creating a depth-1 area ensures a
same-named depth-2 leaf in the same transaction when the area has no active
children. Terminal depth-1 is transitional only until backfill remaps FKs.
- Vacancy uses effective-dated requirement minus effective-dated occupancy. A null
sevadar or placeholder person must not represent vacancy.
- Occupancy without applicable requirement appears as `Unconfigured demand` on board
and report. Routine fill/replace/move into unconfigured team/post is blocked; end
and correction remain available.
- Singular requirements, including normal 2IC count of one, reject duplicate
occupancy and concurrent races. Approved over-allocation policy is explicit;
operator free text cannot create capacity.
- Requirement periods use inclusive centre-local dates and positive counts. Current
non-superseded periods for one event/team/role cannot overlap; at most one applies
on as-of date. Requirement change closes old period before new period starts.
- Compliance tags use stable codes, effective dates, owner/revision and audit history.
Certificate/alert rules consume tag as-of date; renaming team does not change rule.
- Compliance-tag periods use `[effective_from, effective_until)` centre-local dates.
Current non-superseded periods for one team/tag cannot overlap; at most one revision
applies on selected as-of date. Atomic successor activation closes prior period.



### Dates and lifecycle

- Start/end are inclusive centre-local business dates. Instants and audit times use
timezone-aware UTC. End date cannot precede start date.
- `ACTIVE` is confirmed open-ended assignment. `CLOSED` is confirmed assignment with
fixed end date. `CANCELLED` contributes no occupancy. `INACTIVE` is legacy-only and
not selectable in new workflows.
- Display precedence is `Cancelled`, then `Scheduled` when start is future, then
`Past` when end is before as-of date, then `Ending` when end is present, else
`Current`. A `CLOSED` row with future end remains occupied through that date and is
labelled `Ends on <date>`, not misleadingly shown as past.
- Effective transition date `D` defaults each conflicting old assignment to end on
`D - 1 day` with `CLOSED` status, and starts new assignment on `D`. Service writes
both sides; operator cannot save only new row.
- Conflict scheduled on/after `D` is not closed on `D - 1`. It needs explicit
`CANCELLED` (never commenced), reschedule/correction or non-overlapping new end;
preview cannot generate end-before-start assignment.
- For `End`, `D` is first vacant day and selected assignment ends `D - 1 day`.
- Deliberate gap needs bounded reason and impact preview. Conflicting overlap is
rejected unless accepted conflict policy classifies assignments as compatible.
- Past or future as-of reads use dates, not current frontend state or most recently
created row.
- Finished/cancelled records are immutable outside correction/reversal. Correction
preserves original revision, actor, reason and before/after values.



### Transition command

- Every API route uses a Pydantic request model. Routine allocation uses one typed
transition command, not independent patches to status, end date and new record.
- Command includes Event context, effective date, target team/role, explicit outgoing
assignment ID/revision for `Replace` or `End`, incoming sevadar where applicable,
expected requirement/conflicting-assignment revisions, vacancy resolutions and
idempotency key.
- Command includes one resolution per conflicting assignment: assignment ID/revision,
action `CLOSE_BEFORE_D`, `CANCEL_SCHEDULED`, `RESCHEDULE`, or
`KEEP_AND_END_NEW`, required proposed dates and bounded reason. Started conflict may
close before `D`; scheduled conflict cannot use that action. `KEEP_AND_END_NEW`
requires new assignment end before conflict start.
- Service loads outgoing assignment by ID/revision and all assignments for incoming
person whose effective range overlaps proposed range on or after `D`, including
scheduled assignments. It validates eligibility/certificates and computes impact.
- Commit compares preview inputs/revisions again and atomically closes old records,
creates new record, writes allocation issues and appends audit/outbox evidence.
Stale input or any failed row rolls back interactive operation.
- Exact replay returns prior result. Changed replay, stale preview or conflicting
writer rejects without partial effects.
- Bulk commands have reviewed row/chunk/time bounds. They use same rules and report
durable per-row outcomes; partial success occurs only between committed chunks.
- Retirement uses separate bounded typed command containing retirement effective
date, exact IDs/revisions for every current or scheduled assignment and vacancy
resolutions. Started assignments overlapping retirement date become `CLOSED` on
`D - 1 day`; assignments starting on/after `D` become `CANCELLED`. Service locks
and rechecks complete affected set, then commits all assignment, issue, sevadar
status and audit changes together. Any stale/missing row or failed action rolls
back whole retirement. Above approved interactive bound, retirement rejects until
separate End actions complete; retirement never uses partial bulk chunks.



### Vacancy resolution

- Preview lists every vacancy and over-allocation created in target and source teams,
including vacancy caused by moving incoming person out of current post.
- Each new vacancy must have replacement in same operation, or an explicit open
allocation issue with reason, responsible owner and review date. Operator may
cancel operation to request missing information.
- Known valid move may commit with explicit open issue. Old assignment must not stay
falsely current only to make board appear staffed.
- Filling vacancy or changing requirement records `resolution_effective_date` on
linked issue. Future-dated resolution remains `Scheduled`; issue closes only when
that date arrives and fresh vacancy calculation for that date returns zero. An
acknowledgement never suppresses vacancy from board, report, count or export.



### Permissions and audit

- Reads require centre-scoped `seva.read`; requirement and assignment writes require
centre-scoped `seva.write` pending accepted narrower permission split.
- Cutover migrates existing role grants and routes from runtime `sevadar.read/write`
use to target `seva.read/write`; allow/deny and rollback tests prevent access loss or
accidental widening.
- Read-only roles receive no misleading mutation controls. Role label alone never
bypasses permission and centre policy.
- Requirement revisions, previews committed, transitions, vacancy acknowledgements,
corrections and bulk outcomes record actor, UTC time, centre-local effective date,
reason where required, operation key and before/after revisions.



### Seva demand (Decision 029)

- `seva_demand` is the write/source model for planned headcount. Spec 10 owns the
read-only Met/Over/Short report and CSV; this section does not redefine export
provenance.
- Persist one active row per `(event_id, leaf seva_area_id)` among non-deleted rows.
Soft-deleted rows are excluded from selectors and reports; a replacement unique key
is allowed after soft-delete. Duplicate active keys reject at API and DB.
- `required_count` ≥ 0 (zero allowed); negative rejected. Notes optional and ≤ 255.
Do not store allocated counts on demand.
- Event and leaf area must share compatible event type. Reject Attendance Register /
legacy `ATTE` areas via the existing exclusion set; invent no parallel catalogue.
- Centre scope follows the event under Decisions 012 and 017. Parent+satellite
inheritance and satellite-only isolation apply to every demand selector and write.
- Demand create/update/soft-delete never creates, ends, or rewrites `seva`
assignments. Team-wise staffing requirements (Decision 025) remain a separate
entity; neither table is a substitute for the other.
- Permissions: centre-scoped `seva_demand.read` and `seva_demand.write`. Demand
mutations use the canonical audit writer in the same transaction (Decision 018).
Mutation rollback rolls back its audit event.
- Legacy map `SevaDemand` via event and leaf seva-area aliases; preserve
`required_count` and notes; never invent allocated history. Map v1 ACTV to
`SevaStatus.ACTIVE` with `deleted_at IS NULL` for allocated counts consumed by
Spec 10.



## Primary UX

1. Open `Seva allocation`; select explicit Event context and effective date.
2. Review teams grouped by required, filled, vacant and over-allocated posts. Default
  focus is items needing action, not sevadar directory.
3. Choose `Fill vacancy`, `Replace`, `Move` or `End` from team/post. Replace/end
  identifies exact outgoing assignment; `D` means first vacant day for end.
4. Select sevadar where needed. Show eligibility and current conflicting seva before
  confirmation.
5. Show one impact preview containing outgoing target occupant, incoming person's old
  post, computed `D - 1 day` closures, new start and all resulting vacancies.
6. Resolve each vacancy with replacement or explicit owner/review follow-up. Confirm
  once.
7. Show affected teams, saved records and unresolved issues after commit.

Sevadar profile shows derived current assignments and full history. Its routine
allocation action opens this journey with sevadar preselected. Profile retains a
permission-gated correction action; it does not offer independent routine status,
date and role edits.

Forms preserve entered values after validation errors. Errors use plain labels and
state corrective action. Team board and preview are keyboard-complete, responsive
and do not encode vacancy/status by colour alone.

Demand entry (Decision 029) lives at `/allocation` (sidebar **Allocation**,
`seva_demand.read`/`write`): select Event and Sub-area (assignable leaf), create or
edit `required_count`/notes, soft-delete when retiring a demand row. The demand
list shows Category, Area and Sub-area as separate columns (v1 Seva Demand
parity); write key remains the leaf. It is separate from the team allocation
board and does not offer assignment mutation controls. The allocation-gap report
UX lives in Spec 10 at `/reports/allocation`.

## Acceptance

- [ ] Full event admin workflow and taxonomy hierarchy validation pass.
- [ ] Staffing requirement changes are effective-dated, audited and cannot infer
  policy from current occupants; overlap and boundary rules admit one applicable
  current revision per event/team/role/date.
- [ ] Team compliance-tag changes are effective-dated/audited; child-contact rules use
  stable tag and never team-name text matching.
- [ ] Compliance-tag adjacent boundaries, overlap/stale activation and historical
  as-of reads return one deterministic revision.
- [ ] 2IC replacement atomically closes outgoing target occupant, resolves each
  incoming-person conflict through valid close/cancel/reschedule/bounded-new-end,
  starts new assignment and exposes any source vacancy.
- [ ] Normal transition applies `D - 1 day` and `CLOSED` to started conflicting old
  records; scheduled conflicts require explicit cancel/reschedule/bounded-new-end.
  Operator cannot omit resolution or commit half transition.
- [ ] Missing replacement data creates explicit owned vacancy issue or cancels
  operation; no fake person, silent gap or stale old assignment.
- [ ] Assignment without applicable requirement stays visible as `Unconfigured
  demand`; allocation into that post is blocked without hiding existing history.
- [ ] Assignment state/date transition table covers all legal and illegal create,
  transition, finish, cancel and correction cases.
- [ ] Past, current, ending and future as-of board/profile/report results agree at
  inclusive date boundaries and Australian timezone/DST cases.
- [ ] Display-state table proves precedence for every legal status/date combination.
- [ ] Cross-centre event/team/requirement/sevadar combinations are rejected.
- [ ] Inactive Event or effective date outside optional Event dates rejects new
  transition while historical reads remain available.
- [ ] Concurrent allocation to singular post admits one writer and leaves no partial
  old/new records for rejected writer.
- [ ] Missing start dates, deleted/quarantined rows and superseded corrections never
  count as occupancy; migration quarantines unresolved rows before write enablement.
- [ ] Future fills/requirement changes schedule issue resolution; issue closes only
  after `resolution_effective_date` vacancy recalculation returns zero.
- [ ] Retirement command handles every current/scheduled assignment and resulting
  vacancy in one bounded transaction; stale/missing/over-bound input rejects with no
  sevadar or assignment status changes.
- [ ] Permission migration preserves intended assignment operators and proves
  `seva.read/write` allow/deny behaviour without widening centre scope.
- [ ] Before AV-02-02 `RETIREMENT_ACTIVE`, current approved search and any existing
  availability filter remain available only as a read-only migration-safety view; it
  cannot affect assignment or eligibility, and no new availability scope may be added.
- [ ] After AV-02-02 `RETIREMENT_ACTIVE`, availability is retired and cannot become an
  assignment filter.
- [ ] Bulk actions are bounded, idempotent and report partial failures by row/chunk.
- [ ] Team board and transition journey pass keyboard, screen-reader, mobile and
  status-not-colour-only checks.
- [ ] Decision 029: duplicate active `(event_id, seva_area_id)` rejected; zero
  `required_count` accepted; negative rejected; soft-delete excludes row and allows
  replacement unique key.
- [ ] Decision 029: Attendance Register / event-type mismatches rejected on demand
  write; two-centre isolation and parent/satellite scope hold.
- [ ] Decision 029: demand mutate cannot create or rewrite `seva`; omitted-writer /
  rollback rolls back the demand audit event; `seva_demand.read/write` allow/deny
  without widening centre scope.



## Test First

- Capture current failures: new assignment can coexist with unclosed current row;
profile-only update can vacate source post invisibly; invalid status/date pairs
save; two writers can fill one singular post.
- Decision 029 first reds live under Plan 25 Package 1
(`app/tests/test_seva_demand.py`): unique key, zero vs negative count, Attendance
Register reject, event-type mismatch, centre isolation, soft-delete replacement.
- Add service/API table tests for requirement periods, vacancy calculation,
`D - 1 day`, future-effective transition, gaps, overlap, correction and replay.
- Add transaction fault tests after each close/create/issue/audit write; expected
result is complete operation or no assignment effects.
- Add migration fixtures for valid `INACTIVE` mapping, null starts across every
status, contradictory rows, deleted/superseded rows, duplicate singular posts,
ambiguous team/Event mapping and missing requirements.
- Add browser tests for 2IC replace/move, incomplete management request, stale preview,
read-only role and profile-to-team handoff.
- Reconcile board, profile and report output against one dated golden fixture.



## Implementation Plan

1. Decision 029 slice: Plan 25 Package 1 delivers `seva_demand` schema, permissions
  and centre-scoped CRUD; Spec 10 / Plan 25 Packages 2-3 consume the allocation-gap
   read model and CSV. Do not block Plan 25 on Decision 025 acceptance.
2. Approve Decision 025 for the team-wise slice; inventory team mappings, role labels,
  assignment conflicts and staffing requirement sources.
3. Add owner-plan forward schema for effective-dated staffing requirements,
  assignment lifecycle/correction revisions and allocation issues; preserve existing
   history and quarantine ambiguity (Plan 02).
4. Add requirement, occupancy, vacancy and impact selectors with centre/as-of bounds.
5. Replace routine independent assignment mutation with preview/commit transition
  service and Pydantic API commands; keep explicit correction boundary.
6. Add team allocation board and redirect profile routine actions into it.
7. Hand owner-approved team-wise constraints to Plan 12. Spec 10 continues to own
  Decision 029 report/export separately from any future Decision 025 vacancy report.
8. Run migration, state, concurrency, permission, accessibility, browser and
  independent QA gates before enabling team-wise writes.



## Recovery

Forward migration preserves all assignment rows and emits mapping/reconciliation
reports. Feature enablement waits for approved requirements and zero unexplained
singular-post conflicts. Failed transition retries by idempotency key. Rollback turns
off team-wise writes; it must not delete requirements, issues, corrections or
transition history.

## Final Evidence

Decision/spec approval, reviewed mappings and requirement sources, migrations,
reconciliation counts, state/concurrency/API/browser tests, board-profile-report
golden fixture, accessibility evidence, independent QA, changed files, skipped
checks and residual risks.