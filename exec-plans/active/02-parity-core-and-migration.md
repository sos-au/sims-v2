# Core Parity and Data Migration

Status: Draft
Owner: Lead developer
Authority: `parity/v1-v2-register.md`, `product-specs/03-community-members-families.md`,
`04-sevadar-lifecycle.md`, `06-events-seva-taxonomy-assignments.md`,
`11-data-import-migration.md`

## Sequence

1. Centres and reference data.
2. Members, families and duplicate review.
3. Sevadar profile and catalogue workflows.
4. Events, taxonomy and assignments.
5. Migration reconciliation and owner sign-off.

## Rules

- Each package starts with parity acceptance tests derived from v1 outcomes.
- Existing v2 schemas may be changed before production, but migrations remain
  reviewable and data mapping is explicit.
- No package introduces hidden feature retirement.
- Every package tests two-centre scope, inactive records and invalid related IDs.
- This plan owns Member/Sevadar canonical-field reconciliation, legacy address fanout,
  family period schema/workflow and migration. Plan 07 consumes profile/address
  handoff for centre-scoped visibility; Plan 12 alone adds final database/runtime
  family no-overlap guard.
- Family membership migration preserves `[effective_from, effective_until)` history.
  Unknown start stays null; current links stay open-ended. Plan 02 validates overlap
  inputs and hands period contract to Plan 12 without claiming final enforcement.
- Inventory every distinct legacy code. Versioned reviewed static CSV/JSON maps each
  value to canonical enum/reference, quarantine or explicit retirement. Migration
  and Plan 05 fixture seeds consume that same artefact; unknown values fail closed.

## Migration Handoff

The package cannot close until the reconciliation plan has source/target counts,
duplicate candidates, unresolved references, checksums, representative samples,
canonical-field mismatch/freeze results, address fanout counts/hashes, family-period
overlap inputs, Plan 07/12 handoff, code-mapping coverage/version/digest and a named
owner for every exception.

## Exit Criteria

Core member/sevadar/event/seva outcomes pass parity tests and v2 schema
improvements are captured in the register. Legacy retirement remains blocked by
open QR, cards, documents, reports, audit or approved deferrals.
