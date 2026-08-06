# Core Parity and Data Migration

Status: Draft
Owner: Lead developer
Authority: `parity/v1-v2-register.md`, `product-specs/03-community-members-families.md`,
`04-sevadar-lifecycle.md`, `06-events-seva-taxonomy-assignments.md`,
`11-data-import-migration.md`, `decisions/025-team-wise-seva-allocation.md`,
`decisions/028-retire-availability.md`, `24-retire-availability.md`,
`decisions/031-family-owned-household-address.md`

## Sequence

1. Centres and reference data.
2. Members, families and duplicate review.
3. Sevadar profile and catalogue workflows.
4. Events, taxonomy, team staffing requirements and atomic assignment transitions.
5. Migration reconciliation and owner sign-off.

## Progress

- [x] Decision 031 family ownership is implemented for creation, assignment and
  read paths. Existing-family selection now searches active member names as well
  as suburb; regression coverage is in `test_family_owned_address.py` and
  `family-utils.test.ts`.
- Verification evidence (2026-08-06): disposable `.env.test` run passed 345
  backend tests at 70.49% coverage; frontend passed 11 unit and 4 component
  tests, typecheck, build and contract checks; browser harness passed 8 desktop
  and mobile tests; schema-reference, documentation, Compose and dependency
  audit checks passed.
- Evidence target: candidate commit `64e95a3` on top of `origin/main` `bcc77ae`.
- [ ] Family-period history, duplicate review, reconciliation and owner sign-off
  remain open. Plan remains Draft.

## Rules

- Each package starts with parity acceptance tests derived from v1 outcomes.
- Existing v2 schemas may be changed before production, but migrations remain
  reviewable and data mapping is explicit.
- No package introduces hidden feature retirement.
- Plan 24 owns availability retirement guard, evidence and cleanup. Plan 02 may
  proceed with non-availability packages under existing authorities. Its availability
  migration steps remain blocked until Decision 028 is Accepted, Plan 24 provides
  `AV-01-02` and `AV-02-02` in `READY` state, Plan 02 owner accepts both, and both
  reach `RETIREMENT_ACTIVE`. As of 2026-08-05 cutover: `AV-01-02` and `AV-02-02`
  are `RETIREMENT_ACTIVE` (`evidence/retirement/plan-24-availability-retirement-active.json`);
  Plan 24 drop revision `0056_drop_sevadar_availability` removes the table.
- Every package tests two-centre scope, inactive records and invalid related IDs.
- This plan owns Member/Sevadar canonical-field reconciliation, family period
  schema/workflow and migration. Decision 031 owns household suburb/state/postcode
  on `family` with mandatory membership; person-level suburb writes are retired.
  Plan 07 consumes profile/address handoff for centre-scoped visibility; Plan 12
  alone adds final database/runtime family no-overlap guard.
- Family membership migration preserves `[effective_from, effective_until)` history.
  Unknown start stays null; current links stay open-ended. Plan 02 validates overlap
  inputs and hands period contract to Plan 12 without claiming final enforcement.
- Inventory every distinct legacy code. Versioned reviewed static CSV/JSON maps each
  value to canonical enum/reference, quarantine or explicit retirement. Migration
  and Plan 05 fixture seeds consume that same artefact; unknown values fail closed.
- Team-wise allocation package starts only after Decision 025 acceptance and Spec 06
  approval. It uses assignable taxonomy leaves where mapping is exact; no duplicate
  team hierarchy or inferred staffing policy.
- Requirement and assignment migration separately reconcile expected posts and actual
  occupancy. Existing occupants may suggest review rows but cannot establish required
  counts. Ambiguous team/Event mappings, multiple matching active Events,
  contradictory status/dates, overlaps, duplicate singular posts and null-start rows
  of every status quarantine.
- Every fill/start/move/replace/end action uses one preview/commit transition service
  transaction. No package may preserve independent profile create/edit as competing
  assignment authority.
- Package hands Plan 12 owner-approved status/date, effective-period and singular-post
  constraints; Plan 12 does not redesign allocation workflow.
- Plan 02 owns source-domain additions required by Plan 23: guardian relationship/
  evidence contract on Member/family side and effective team compliance-tag contract
  in Spec 06. Handoff includes schema/API revision, selectors, permissions and tests;
  Plan 23 consumes and must not recreate source tables.

## Plan 23 Source Handoff

- Guardian source package owns typed relationship/evidence, effective state and
  centre-scoped selector under Member/family domain. First red:
  `uv run --env-file .env.test pytest app/tests/test_guardian_evidence.py -q` fails
  parent-versus-guardian, unknown, effective-date, permission and cross-centre cases.
- Team compliance source package owns effective `[from, until)` tag records and as-of
  selector under event/seva domain. First red:
  `uv run --env-file .env.test pytest app/tests/test_team_compliance_tags.py -q`
  fails overlap, adjacent boundary, stale activation, team rename and centre scope.
- Handoff evidence: forward migrations, Pydantic API/client contracts, stable codes,
  source selector revisions, permission allow/deny matrix and exact test results.
- Acceptance requires guardian selector never infer legal guardian from `Parent`, and
  compliance selector never infer `CHILD_CONTACT` from editable team name. Plan 23
  may activate only after both handoffs accepted.

## Migration Handoff

The package cannot close until the reconciliation plan has source/target counts,
duplicate candidates, unresolved references, checksums, representative samples,
canonical-field mismatch/freeze results, address fanout counts/hashes, family-period
overlap inputs, Plan 07/12 handoff, code-mapping coverage/version/digest, team/Event
mapping, staffing requirement source, assignment/vacancy reconciliation and a named
owner for every exception.

## Exit Criteria

Core member/sevadar/event/seva outcomes pass parity tests. Team board, profile and
allocation/demand report agree on dated occupancy; move/replace tests prove atomic
old-record closure and explicit source vacancies. V2 schema improvements are
captured in register. Legacy retirement remains blocked by open QR, cards, documents,
reports, audit or approved deferrals.
Plan 23 source handoff additionally needs guardian/compliance selectors and acceptance
evidence above; it does not make notification inbox part of parity exit.
