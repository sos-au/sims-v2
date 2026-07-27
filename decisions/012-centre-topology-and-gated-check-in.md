# Decision 012: Centre Topology and Gated Check-in

Status: Review
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Architecture, Security, Centre Operations

## Decision Requested

Define centre types, satellite reporting, hosted multi-centre visibility and
certificate-gated check-in without weakening local centre isolation.

## Proposed Direction

- Centre type is configurable reference data, not a hard-coded enum. Initial
  values may include satsang and construction.
- `parent_centre_id` is nullable and self-referencing. A satellite retains its own
  operational identity and data ownership.
- Parent reports include satellites only through an explicit report scope and
  record included centre IDs; ordinary centre queries do not inherit children.
- Hosted users may hold authorised access to multiple centres. Profile lookup,
  check-in and exports expose only policy-approved fields and record the active
  centre context.
- Local deployment defaults to one centre and rejects cross-centre access unless
  its declared mode explicitly enables it.
- Certificate-gated check-in is configured by centre and applicable context
  such as event, seva area or assignment. Manual and QR paths use one service.
- Current skills catalogue is global in v2; migration must decide whether skills
  become centre-scoped before changing assignments.

## Open Decisions

- Final centre type values and whether any types inherit configuration.
- Whether satellites may share catalogues or only report upwards.
- Exact check-in gate contexts and waiver/review authority.
- Whether hosted profile visibility permits full profile, masked profile or only
  check-in confirmation fields.
- Whether skills remain global or become centre-scoped.

## Acceptance Evidence

- Parent/satellite report scope is explicit, bounded and audited.
- Cross-centre lookup and check-in tests cover hosted and local profiles.
- Centre type, parent relationship and deactivation migrations preserve history.
- Missing, expired, pending-review and waived certificates produce distinct,
  deterministic check-in outcomes.
