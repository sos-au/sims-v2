# Decision 019: Schema Foundation Before Production

Status: Approved
Date: 2026-07-27
Owner: Lead developer
Approvers: Architecture, Security, Product, QA
Approval evidence: User approved Decision 019 on 2026-08-01; listed defaults remain in force pending implementation evidence.

## Decision Requested

Decide whether SIMS v2 should retain its current backend schema or undergo a
targeted foundation pass before production.

## Recommendation

Retain broad domain shape and improve it through forward migrations. Do not
rewrite the schema wholesale. Current members, families, sevadars, waitlist,
rotation, attendance, event and catalogue boundaries are useful; several
cross-cutting contracts are not yet safe to freeze.

## Required Before Production

- Replace vendor-shaped external subject columns with provider-neutral
  identity-account records and local credentials/sessions.
- Add effective site placement and external-ID alias tables.
- Move all instants to timezone-aware UTC and make `updated_at` update reliably.
- Add UUIDv7/internal ID migration plan plus immutable human/legacy references.
- Add centre type/parent-site policy where approved and enforce related-record
  centre consistency.
- Replace limited `AuditLog` semantics with canonical audit events, coverage,
  redaction and access evidence.
- Add ID-card register, QR-token history and card-artifact links.
- Add attendance capture provenance, import batches and retrospective-entry
  metadata.
- Add import/reconciliation/merge entities and external source mappings.
- Keep `Member.birth_year` and `Member.current_occupation` canonical person facts.
  Existing duplicate Sevadar columns remain retained but frozen until inventory,
  backfill and read/write reconciliation prove a later removal safe; no drop in this
  foundation pass.
- Preserve owned-address semantics. Legacy shared address rows fan out into
  independent owner values/rows. Do not expand street-address capture or change the
  current address schema/UI before explicit Product/Privacy review.
- Add typed document requirements and stronger file-to-domain relationships.
- Add database constraints for date/status rules, duplicate junction rows,
  certificate history and required uniqueness.
- Prove migrations on each retained database profile before release.

## Existing Shape To Retain Unless Requirements Change

- Separate member, family and sevadar entities.
- Centre foreign keys on core operational records.
- Waitlist and rotation domain models.
- Centre-scoped certificate/document catalogues.
- Database file metadata separated from storage bytes.
- Alembic as schema history authority.

## Deliberately Defer

- Full event-sourced rewrite.
- Generic EAV model.
- Separate database per centre.
- Centre-scoping shared skills/seva areas unless independent local values are
  required and approved.
- Speculative fields for unapproved future modules.

## Current Gaps Observed

- `AuditBase` uses naive `datetime.utcnow()` and does not define reliable update
  automation.
- `UserCentreRole` has no effective start/revocation model beyond expiry.
- `File.entity_type/entity_id` is polymorphic without database foreign-key
  integrity.
- `Sevadar` stores only current and previous QR values, not full token history.
- No ID-card, import-batch, merge, external-alias or check-in-requirement tables
  exist.
- `Seva` date/status invariants and several many-to-many duplicate constraints
  require database enforcement.

## Acceptance Evidence

- Schema inventory maps every proposed field/table to routes, services, frontend
  contracts, migrations, fixtures and reports.
- Forward migrations preserve current data and have rollback/recovery evidence.
- Two-centre tests prove ownership, placement and related-record isolation.
- Fresh `alembic upgrade head` plus seed fixtures creates valid state.
- No schema item is marked complete from model presence alone.
- Member/Sevadar field sweep proves all reads and writes use Member canonical values,
  duplicate Sevadar columns remain unchanged/frozen and no data is dropped.
- Address migration tests prove one owner's correction cannot change another owner;
  schema/UI review records any later address expansion separately.
