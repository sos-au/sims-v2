# Decision 005: User-Facing Identifiers and UUIDv7

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Product, QA
Related: Decision 020 (`Review`; proposes amendment, no effect until accepted)
Approval evidence: Legacy accepted baseline; ratification pending under 2026-07-27 gate

## Decision Requested

UUIDv7 for internal global identity. Expose stable searchable human refs for members, families, sevadars.

## Decision

- Internal PKs = UUIDv7 from Python 3.14.
- Human refs separate, immutable:
  - `SGT-MEL-000001` — Sangat members;
  - `FAM-MEL-000001` — families;
  - `SVD-MEL-000001` — sevadars.
- Centre code = immutable namespace part. Retired codes never reused.
- Refs unique per entity type, globally unique across centre DBs.
- Legacy numeric IDs stay in explicit `legacy_*_id` mapping fields.
- Ref lookup: exact, authenticated, centre-scoped. Not replace authorisation.
- UUID = merge authority. Human-ref collision blocks merge till resolved.

## Consequences

Per-centre counters easy locally, stay globally unique via immutable centre namespace. Merge preserves UUID + ref. Centre-code collision → reconciliation assigns new display ref, keeps old ref as historical alias.

## Acceptance

- Concurrent local allocation → no duplicate refs.
- Two centre DBs merge, no UUID collision.
- Ref collision → reviewable error, not silent rewrite.
- URLs and QR payloads never expose sequential refs as security tokens.
- User can search exact ref inside authorised scope.

## Pending Amendment Boundary

Decision 020 proposes moving legacy IDs from fixed `legacy_*_id` fields into provenance-rich external-alias table, plus clarifying display/search precedence. Till Decision 020 accepted or rejected, this decision binding and identifier implementation blocked from picking either storage model.
