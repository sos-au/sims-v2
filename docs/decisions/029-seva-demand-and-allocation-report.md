# Decision 029: Seva Demand and Allocation Report

Status: Accepted
Date: 2026-07-30
Owner: Lead developer
Approvers: Product, Seva Operations, Security, QA
Related: Decisions 003, 012, 013, 017, 018, 019, 024, 025, 028 and 030; PAR-020

## Decision Requested

Settle planned seva headcount (demand) versus live active assignments for
PAR-020. Keep Tour EOI capacity planning and rotation roster allocation out of
this record.

## Recommendation

Persist `seva_demand` per event and leaf seva area. Compute allocated supply from
distinct non-deleted `seva` rows with `status=ACTIVE`. Ship a centre-scoped
read-only variance report and CSV export. Do not store allocated counts on demand.
Do not add a Supply entity, inventory module or Tour publish path. Demand never
creates or rewrites seva assignments. Report paths never mutate demand or seva.

## Demand and Allocated Supply

- `seva_demand`: UUIDv7 PK; `event_id`; leaf `seva_area_id` (same assignable leaf
used by `seva`); `required_count` ≥ 0 (zero allowed); optional notes ≤ 255;
`deleted_at`; standard audit columns.
- Unique among non-deleted rows on `(event_id, seva_area_id)`. Soft-deleted rows
excluded from the report; replacement unique key allowed after soft-delete.
- Event and area must share compatible event type. Reuse existing Attendance
Register / `ATTE` exclusion set; invent no parallel catalogue.
- Centre scope follows the event under Decisions 012 and 017.
- Allocated = count distinct `sevadar_id` where event and area match,
`status=ACTIVE`, `deleted_at IS NULL`. `INACTIVE`/`CLOSED` never count. Role
does not multiply headcount.
- Live read against current `seva` unless an export freezes an explicit snapshot
hash at generation time (Decision 013 / Spec 10).



## Allocation Report

- Read model over active demand rows: required, allocated, variance
(`allocated − required_count`), status `Met` / `Over (+n)` / `Short (n)`.
- Row, demand list and CSV expose Category, Area and Sub-area as separate
display fields (v1 list/CSV parity). Demand still keys on the assignable leaf
`seva_area_id`; category/area are ancestry labels, not alternate write keys.
- Filters (event, category, area, sub-area) apply before summary totals and CSV
TOTAL. Same Met/Over/Short rules for row, summary and TOTAL.
- CSV: filter context, rows (including category/area/sub-area names), TOTAL;
formula-neutralised; bounded; frozen scope, checksum and generation audit per
Decisions 013 and 018. Export permission never follows from report read alone.
- Permissions: `seva_demand.read`, `seva_demand.write`, `reports.allocation.read`,
`reports.allocation.export`. Demand mutations and material exports use the
canonical audit writer in the same transaction (Decision 018). Denied export
leaves denial evidence, not a partial artefact.
- Demand CRUD lives in seva/planning at `/allocation` (create, edit
`required_count`/notes, soft-delete). Report read/export lives in reports at
`/reports/allocation` with a footer TOTAL row under the result list (v1
changelist Summary parity; Decision 029 status strings). Tour allocations stay
under Decision 024.



## Defer

- Tour EOI, eligibility, versioned publish, Prashad and `tour_*` allocation.
- Rotation proposals, waitlist allocation signals and final rotation sheets.
- Inventory, procurement, recipes and dietary tracking.
- XLSX export beyond CSV (may follow the same provenance contract later).



## Migration

- Map legacy `SevaDemand` via event and leaf seva-area aliases. Preserve
`required_count` and notes. Never invent allocated history.
- Map v1 ACTV semantics to `SevaStatus.ACTIVE` with `deleted_at IS NULL`.
- Rebuild the report as an API read model. Do not migrate the Django proxy.



## Acceptance Evidence

- Duplicate active `(event_id, seva_area_id)` rejected at API and DB; zero demand
accepted; negative rejected.
- Attendance Register areas and event-type mismatches rejected on demand write.
- Allocated count ignores inactive, closed and soft-deleted seva; one sevadar
once per event+area.
- Met / Over / Short golden cases match row, filtered summary and export TOTAL.
- Report rejects writes; two-centre isolation and parent/satellite scope hold.
- Export without `reports.allocation.export` denied; authorised export carries
checksum, frozen filters and audit event; formulas neutralised.
- Demand mutate rollback rolls back its audit event.

