# Decision 025: Team-wise Seva Allocation

Status: Review
Date: 2026-08-01
Owner: Lead developer
Approvers: Seva Management, Centre Operations, Product, Architecture, QA
Related: Decisions 003, 012, 017, 018 and 024
Approval evidence: Pending named approver review.

## Decision Requested

Make team staffing, not an individual sevadar profile, the primary workflow for
ordinary seva allocation. Store expected posts separately from actual assignments,
derive vacancies, and make each move or replacement one atomic dated transition.

## Current Problem

Current entry starts from one sevadar and permits role, dates and status to change
independently. This hides team-wide effects. For example, management may request
that a team's 2IC change without saying that the incoming 2IC's former post then
becomes vacant. An operator can also create the new record but forget to end the
old record or change its status to `CLOSED`.

These are workflow errors, not operator training failures. The system must show the
full staffing effect and write all related records together.

## Decision

### Terms and authority

- An **allocation context** is one explicit Event. Event supplies centre and event
  type; selected team must belong to that event type. Routine writes must not choose
  the first matching active event implicitly. Event must be active, and transition
  effective date must fall within its optional inclusive start/end dates. Null event
  boundary is open-ended; historical reads remain available after deactivation.
- A **team** is an assignable leaf in the seva taxonomy for one allocation context.
  Do not create a second team hierarchy where the existing leaf maps
  exactly. Any centre where "team" does not map to one leaf needs reviewed mapping
  before migration.
- A **post** is an expected role within a team. "2IC" is the operator label for the
  canonical Assistant Coordinator role. Labels may be localised; canonical meaning
  and history do not change with a label.
- A **staffing requirement** records event, team, role, positive required count,
  inclusive centre-local effective dates, over-allocation policy and current
  revision. For one event/team/role, current non-superseded requirement periods must
  not overlap. At most one requirement applies on an as-of date. Requirements are
  authoritative for what should be filled; no applicable requirement means no
  approved demand, not zero-filled demand.
- A **seva assignment** records who fills a team/role over an inclusive centre-local
  business-date range. Assignments are authoritative for actual occupancy.
- A **vacancy** is derived for an as-of date when required count exceeds valid
  occupancy. Never represent a vacancy with a placeholder person or an assignment
  whose sevadar is null.
- Assignment without applicable staffing requirement appears as `Unconfigured
  demand`, not zero vacancy or valid over-allocation. Board/report includes occupant
  and missing requirement. Routine fill/replace/move into that team/post is blocked
  until requirement exists; end and correction remain available.
- An **allocation issue** records an explicitly acknowledged unresolved vacancy,
  reason, responsible owner, review date, source operation and resolution. It does
  not replace the derived vacancy or make the team fully staffed.

### Date and status contract

- Assignment start and end are inclusive centre-local business dates. Open-ended
  assignments have no end date.
- Assignment lifecycle status is service-managed, not an independent operator
  field. `ACTIVE` means confirmed and open-ended. `CLOSED` means confirmed with a
  fixed end date. `CANCELLED` means no occupancy. Existing `INACTIVE` is legacy-only
  and is not selectable for new or corrected records.
- Display-state precedence for valid current revisions is: `Cancelled` when status is
  `CANCELLED`; otherwise `Scheduled` when start is after as-of date; otherwise `Past`
  when end is before as-of date; otherwise `Ending` when end is present; otherwise
  `Current`. A future-end `CLOSED` assignment occupies its post through end date and
  displays as `Ends on <date>`. Frontend state is not authoritative.
- For effective date `D`, normal replacement or move closes each conflicting
  assignment that already started before `D` on `D - 1 day`, sets status `CLOSED`,
  and starts new assignment on `D`. Conflicting assignment scheduled on/after `D`
  cannot receive pre-start end date: preview must explicitly cancel it if it never
  commenced, reschedule/correct it, or shorten new assignment before that start.
  Operator confirms one transition, not separate record edits.
- For `End`, `D` is first vacant day; selected assignment ends on `D - 1 day`. UI may
  ask for "last day served" but must show computed vacancy start before confirmation.
- Default transition is contiguous. A deliberate gap needs a bounded reason and is
  visible in preview. A conflicting overlap is rejected unless approved policy
  classifies assignments as non-conflicting; free-text justification cannot bypass
  that policy.
- `D - 1 day` cannot precede an old assignment's start. Wrong-person, wrong-team or
  wrong-date records use correction/reversal, preserving original and corrected
  revisions, rather than an invalid transition.

### Vacancy calculation

For selected as-of date and context:

```text
occupied = current, non-deleted, non-quarantined, non-superseded assignments
           with status in (ACTIVE, CLOSED)
           where start_date is not null and start_date <= as_of_date
           and (end_date is null or end_date >= as_of_date)
vacant = max(required_count - occupied, 0)
over_allocated = max(occupied - required_count, 0)
```

Requirement and assignment event, centre, event type, team and role must match.
Concurrent writes recheck requirement and assignment revisions. A singular 2IC
requirement therefore cannot gain two occupants through races.

### Primary operator journey

1. Operator opens `Seva allocation`, selects event/allocation context and effective
   date, then sees teams with required, filled, vacant and over-allocated posts.
2. Operator chooses a team/post action: `Fill vacancy`, `Replace`, `Move` or `End`.
   `Replace` and `End` select an exact outgoing assignment.
3. Operator selects incoming sevadar where needed. System loads target assignment by
   ID/revision and every assignment for that person whose date range conflicts with
   proposed range on or after effective date, including scheduled assignments.
4. Impact preview shows old and new records, computed dates/statuses, target
   conflicts, and every vacancy or over-allocation produced across affected teams.
5. Each resulting vacancy must be resolved in preview by assigning a replacement,
   or explicitly left open with reason, responsible owner and review date. Operator
   may cancel and request missing management information instead.
6. One confirmation atomically closes old records, creates new records, records open
   allocation issues and appends audit history. Any stale revision or failed row
   rejects the whole interactive operation.
7. Result returns affected teams and unresolved issues. Team board refreshes from
   authoritative data.

Known valid moves must not be blocked only because management omitted replacement
details. They may leave an explicit, owned vacancy. The system must not silently
hide that vacancy or ask the operator to invent a replacement.

Sevadar profile remains the person's assignment history and correction entry point.
Routine `Add seva` or independent status/date editing is replaced by a link into
the team allocation journey with the sevadar preselected.

### Bulk and external handoffs

- Bulk allocation uses the same preview, date, vacancy and atomic-per-bounded-chunk
  rules. Partial success is allowed only between durable chunks and reports every
  outcome.
- Rotation and Tour allocation may propose or publish assignments, but their
  handoff must call the same ordinary-assignment transition service. They cannot
  bypass staffing requirements, conflicts, vacancy effects or audit history.
- Reports consume effective-dated requirements and assignments. A saved allocation
  issue may explain a vacancy but never suppress it from demand-versus-actual data.
- These are non-governing receiver contracts. Decision 025 does not change rotation,
  Tour or report workflow authority; it governs only creation of ordinary assignments
  and staffing data they consume.

## Permissions and Audit

- Read requires centre-scoped `seva.read`; requirement maintenance and allocation
  transitions require centre-scoped `seva.write` until a narrower accepted
  permission split exists.
- Role names do not grant access by themselves. Desk-based data-entry operators use
  an approved permission assignment and centre scope.
- Requirement changes, previews committed, assignment transitions, vacancy
  acknowledgements and corrections record actor, time, selected effective date,
  reason where required, operation key and before/after revisions.
- UI hiding is not enforcement. API service and database integrity controls reject
  cross-centre links, invalid date/status combinations, duplicate singular posts and
  stale concurrent updates.

## Alternatives Rejected

- **Keep profile-first entry and add warnings.** Rejected: warning still lets operator
  miss source-team impact and save only half a transition.
- **Block every move that creates a vacancy.** Rejected: known changes would remain
  falsely current when management has not supplied replacement details.
- **Create a placeholder "Vacant" sevadar.** Rejected: corrupts person counts,
  history, attendance and audit meaning.
- **Infer required posts from current occupants.** Rejected: current errors would
  become staffing policy and a vacant post could disappear.
- **Store team roster snapshots as authority.** Rejected: duplicates dated
  assignment history. Requirements plus dated assignments reproduce roster state.

## Migration Impact

- Inventory centres where legacy team IDs map to seva taxonomy leaves and each leaf
  has one unambiguous Event context. Ambiguous team/event mappings or several active
  matching events enter review; migration must not guess.
- Import staffing requirements from management-approved data. Existing occupants
  may seed a review suggestion but cannot establish required count automatically.
- Preserve assignment history. Every assignment status needs a non-null reviewed
  start-date mapping or quarantine before occupancy enablement. Map dated `INACTIVE`
  rows to `CLOSED` only through reviewed rule; quarantine contradictory rows.
- Reconcile, per effective date, missing requirements, duplicate singular posts,
  overlaps, status/date contradictions, vacancies and over-allocation before
  enabling team-wise writes.

## Open Approval Questions

- Confirm that every operational team maps to one assignable taxonomy leaf and one
  explicit Event context.
- Approve required role/count templates and over-allocation rules per event/context.
- Approve conflict rules for people who legitimately hold concurrent sevas.
- Approve allowed gap reasons, vacancy review cadence and escalation owner.
- Decide whether requirement maintenance and assignment transitions need separate
  permission codes after first release.

## Consequences and Open Risks

- Centres must approve staffing requirements before team board can identify vacancy.
  Stale demand can produce false gaps, so requirement revisions need owner and review
  date.
- `CLOSED` means fixed end, including future end. Derived labels and precedence must
  prevent operators reading future-ending assignment as already past.
- One transition may affect several teams. Interactive change count needs approved
  bound; larger chains use bounded bulk workflow with durable outcomes.
- Current runtime grants assignment routes through `sevadar.read/write`, while target
  contract uses `seva.read/write`. Permission/grant migration and deny tests must land
  before route cutover.
- Event context currently auto-selects first active match. Ambiguous event data must
  be reconciled before explicit-context writes replace that behaviour.

## Acceptance Evidence

- A 2IC replacement closes outgoing target assignment, resolves each incoming-person
  conflict through close/cancel/reschedule/bounded-new-end contract, creates new
  target assignment and shows resulting source vacancy in one operation.
- Omitting replacement details produces explicit owned vacancy, not a silent gap,
  fake sevadar or stale old assignment.
- Tests prove `D - 1 day`, inclusive boundaries, future transitions, correction,
  conflicting overlap rejection and status/date combinations.
- Scheduled-conflict tests prove no end-before-start row: explicit cancel, reschedule
  or bounded-new-assignment resolution is required and audited.
- Concurrent 2IC allocation admits one occupant and rejects stale second writer.
- Team board, sevadar history, report and export agree for past, current and future
  as-of dates.
- Cross-centre, unauthorised, replayed and partially failed transitions have no
  partial assignment effects.
