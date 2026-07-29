# Decision 005: User-Facing Identifiers and UUIDv7

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Product, QA
Related: Decision 020 (Accepted amendment)
Approval evidence: User ratified current Decision 005 contract on 2026-07-30; approval comment attached to this decision.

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
- Legacy numeric/card values stay as exact string aliases in the provenance-rich
  external-identifier table.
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

## Amendment Boundary

Decision 020 accepted the move from fixed `legacy_*_id` fields to a
provenance-rich external-alias table and clarified display/search precedence.
That amendment is now binding for new identifier implementation.
