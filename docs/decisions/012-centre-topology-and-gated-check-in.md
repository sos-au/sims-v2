# Decision 012: Centre Topology and Gated Check-in

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Architecture, Security, Centre Operations
Approval evidence: Parent-managed satellite operations, selected attendance
entry centre and initial local deployment boundary approved 2026-07-29.

## Decision Requested

Define centre types, satellite reporting, hosted multi-centre visibility and
certificate-gated check-in without weakening local centre isolation.

## Proposed Direction

- Centre type is configurable reference data, not a hard-coded enum. Initial
  values may include satsang and construction.
- `parent_centre_id` is nullable and self-referencing. A satellite retains its own
  centre identity and `centre_id` on operational records, but its data is normally
  maintained in the parent centre's database/deployment. A satellite does not need
  a separate SIMS instance.
- A role assigned to a parent centre inherits active satellite scope for normal
  operational reads and writes by default. An explicit narrower assignment or
  deny rule overrides inheritance. Satellite-only access never expands to its
  parent or sibling centres.
- Parent reports, queries and exports may include inherited satellites, but must
  record the selected/effective centre IDs. Unrelated centres never enter scope
  implicitly.
- Users may hold authorised access to multiple centres. Profile lookup, check-in
  and exports expose only policy-approved fields and record the active/selected
  centre context.
- Initial local deployment supports one parent-centre subtree, including its
  satellites, in one laptop/server database. It rejects unrelated-centre access.
  Hosted deployment is deferred, but preserves the same parent/child semantics.
- Certificate-gated check-in is configured by centre and applicable context
  such as event, seva area or assignment. Manual and QR paths use one service.
- Current skills catalogue is global in v2; migration must decide whether skills
  become centre-scoped before changing assignments.

## Approved Operational Entry Contract

- Sangat attendance entry presents an explicit centre selector containing the
  operator's effective parent/satellite scope. The selected entry centre is
  required in the request, validated by the backend and recorded in the audit
  context; frontend selection never grants access.
- `SangatAttendance` is unique on `centre_id` and attendance date and has no
  event link. Parent operators may enter satellite headcounts while the row
  remains linked to the satellite centre.
- Member home/owning centre remains separate from operational placement. Sevadar
  profile and placement schema must support an explicit effective centre link so
  parent operators can maintain satellite sevadars without silently moving home
  ownership. Operational records always retain their selected centre.
- Parent-managed satellite data is written to the parent deployment/database with
  satellite centre identity, actor, entry centre and audit evidence preserved.

## Open Decisions

- Final centre type values and whether any types inherit configuration.
- Whether satellites may share catalogues or only report upwards.
- Exact check-in gate contexts and waiver/review authority.
- Whether hosted profile visibility permits full profile, masked profile or only
  check-in confirmation fields.
- Whether skills remain global or become centre-scoped.

## Acceptance Evidence

- Parent/satellite inherited scope is explicit, bounded and audited, including
  parent-default access, narrower/deny overrides and satellite-only denial cases.
- Cross-centre lookup and check-in tests cover hosted and local profiles.
- Sangat entry tests prove parent operators can select an authorised satellite,
  cannot select an unrelated centre, and persist the selected centre on the row.
- Profile/schema tests preserve home-centre ownership while supporting explicit
  sevadar operational placement and centre-linked attendance records.
- Centre type, parent relationship and deactivation migrations preserve history.
- Missing, expired, pending-review and waived certificates produce distinct,
  deterministic check-in outcomes.
