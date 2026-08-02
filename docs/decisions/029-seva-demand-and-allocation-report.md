# Decision 029: Seva Demand and Allocation Report

Status: Accepted
Date: 2026-08-02
Owner: Lead developer
Approvers: Product, Seva Operations, Security, QA
Related: Decisions 003, 012, 013, 017, 018, 019, 024, 025 and 028; PAR-020
Approval evidence: Other developer approval in source requirement branch `840296f`; user
confirmed approval is authoritative on 2026-08-02. Decision 025 canonical changes remain
gated on its own acceptance.

Acceptance gate: This decision authorises its bounded demand/report adapter and report
slice against a frozen read-only requirement contract. Canonical staffing-requirement
changes that amend Decision 025 remain gated on Decision 025 acceptance. Decision 028
is a separate availability-retirement decision; it does not change this record's
ordinary seva allocation authority.

## Decision Requested

Settle planned seva headcount (demand) versus dated live assignment occupancy for
PAR-020. Keep Tour EOI capacity planning, rotation roster allocation and Prashad out
of this record.

## Recommendation

Use Decision 025's effective-dated staffing requirement as canonical demand authority,
with a `seva_demand` compatibility/read model only where a bounded migration contract
needs that name. Key demand by Event, assignable team, role and effective dates. Compute
occupancy from dated, distinct, non-deleted, non-quarantined and non-superseded
assignments. Ship a centre-scoped read-only variance report and CSV export. Do not
store allocated counts on demand. Do not add a Supply entity, inventory module or Tour
publish path. Demand never creates or rewrites seva assignments. Report paths never
mutate demand or seva.

## Demand and Occupancy

- `seva_demand` compatibility/read rows map one-to-one to Decision 025 staffing
  requirements: canonical `requirement_id`, source `revision`, Event, leaf team
  `seva_area_id`, role, inclusive effective dates, positive `required_count`,
  supersession and audit metadata. It is not a second authority or standalone write
  table. Requirement updates use revision CAS.
- Only one current, non-superseded effective requirement exists for `(event_id, team,
  role)` on a selected date. A successor starts after the prior period closes.
- Plan 02/Spec 06 owns one ancestor-aware `is_operational_seva` predicate used by
  adapter, report and migration: reject `MASTR` event types and Attendance Register /
  `ATTE` areas or ancestors. Create no parallel catalogue.
- Centre scope follows the Event under Decisions 012 and 017.
- For selected centre-local `as_of_date`, occupancy counts distinct `sevadar_id` on
  assignments matching Event, team and role where status is `ACTIVE` or `CLOSED`, the
  assignment is non-deleted, non-quarantined and non-superseded, `start_date` is
  non-null and on or before the date, and `end_date` is null or on or after the date.
- `ACTIVE` assignments must be open-ended. `CLOSED` assignments must have a non-null
  end date on or after their start date. Malformed status/date pairs are excluded and
  recorded as an owned allocation issue; they must not affect occupancy.
- Role does not multiply occupancy. `INACTIVE` assignments never count.
- An assignment with no applicable Event/team/role requirement is emitted as an
  explicit `Unconfigured demand` row. It is not hidden, treated as zero demand or
  reported as a vacancy. Row grain is Event/team/role. Such a row has nullable
  required and variance values, its distinct occupancy count, and a visible unresolved
  status. Configured and unconfigured totals are separate; `TOTAL` never subtracts
  null requirements. Ending or correcting assignment remains allowed; routine
  fill/replace/move into that team/post is blocked until a requirement exists.
- Demand and occupancy are both selected by effective `as_of_date`. Historical reads
  therefore never compare current demand to old occupancy. Exports freeze an explicit
  snapshot hash at generation time under Decisions 013 and 018.

## Allocation Report

- Demand rows expose required, occupied, variance (`occupied - required`) and status
  `Met`, `Over (+n)` or `Short (n)`. Unconfigured rows use the explicit status above.
- Event, category, area, sub-area and centre filters apply before row summaries and
  CSV `TOTAL`. The same rules apply to filtered totals.
- CSV contains filter context, rows and totals; formula-leading values are neutralised,
  scope is frozen, output is bounded, and checksum/generation audit follow Decisions
  013 and 018. Export permission never follows from report read permission.
- Permissions are `seva_demand.read`, `seva_demand.write`,
  `reports.allocation.read` and `reports.allocation.export`. The adapter is read-only;
  `seva_demand.write`, if exposed after Decision 025 acceptance, delegates to the
  canonical staffing-requirement writer in the same transaction. Material exports use
  the canonical audit writer in the same transaction.
- Plan 25 owns exact adapter/service paths and allocation child paths under reports.
  Plan 02/Spec 06 own canonical requirement and migration execution. Plan 08 retains
  generic report provenance; Plan 13 retains Tour allocation. Permission codes and
  centre-scoped role grants use Plan 01's central access matrix; acceptance requires
  named matrix handoff and allow/deny tests for read, delegated write, report read,
  export and parent/satellite scope.

## Alternatives and Consequences

- Keep demand in spreadsheets: rejected because demand and occupancy cannot be scoped,
  audited or reproduced from one authority.
- Store allocated counts: rejected because counts become stale when assignments change.
- Add a separate Supply entity: rejected because current assignments already provide
  actual occupancy and a second source would diverge.
- Include Tour or rotation allocation: rejected because those workflows have separate
  lifecycle and publication authorities.

## Migration Impact

- Map legacy `SevaDemand` through Event, leaf-team and role aliases for read-only
  analysis against Decision 025 requirement periods. Preserve required counts and
  notes; report collisions and unresolved aliases without creating or changing
  canonical periods, inventing occupancy or adding a second demand authority. Defer
  write/import handoff until Decision 025 is accepted.
- Map v1 `ACTV` semantics to `ACTIVE` only where assignment dates and deletion state
  support the dated occupancy contract. Never migrate an allocated history snapshot.
- Plan 02 owns the shared migration runner. Plan 25 owns mapping rules, collision
  evidence and handoff only; it must not create a second importer.

## Open Risks

- Decision 025 may change staffing terminology or requirement ownership before acceptance.
- Legacy Event, leaf-team and role aliases may collide or be unresolved.
- Plan 10 audit-writer and Plan 08 provenance handoffs are prerequisites, not interim
  implementation paths.
- Dated occupancy requires complete assignment dates, valid status/date pairs and
  explicit correction handling.

## Defer

- Tour EOI, eligibility, versioned publish, Prashad and `tour_*` allocation.
- Rotation proposals, waitlist allocation signals and final rotation sheets.
- Inventory, procurement, recipes and dietary tracking.
- XLSX export beyond CSV.

## Acceptance Evidence

- Authoritative approval evidence for Decision 029 and the Spec 06/10 demand/report
  scope is recorded. Decision 025 approval remains required for canonical staffing-write
  changes and importer handoff.
- Positive effective requirements reject duplicate current revisions and superseded
  ambiguity; zero and negative counts are rejected.
- `MASTR`, Attendance Register and `ATTE` exclusions are tested.
- Dated occupancy ignores inactive, malformed status/date pairs, out-of-range, deleted,
  quarantined and superseded assignments and counts one sevadar once.
- Requirement identity and revision CAS are tested. Configured and unconfigured row
  totals remain separate and historical selection uses effective requirements.
- Unconfigured demand rows appear in report and export; no assignment is hidden.
- Met / Over / Short golden cases match rows, summaries and CSV totals.
- Centre scope, audit rollback, export permission, checksum and formula neutralisation
  are evidenced.
