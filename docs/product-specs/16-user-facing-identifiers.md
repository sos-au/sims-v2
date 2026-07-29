# User-Facing References and UUIDv7

Status: Approved
Owner: Lead developer
Approvers: Product, Migration, Architecture, Security, QA
Last reviewed: 2026-07-30
Approval evidence: User approved Spec 16 with ratified Decision 005, accepted Decisions 017/020 and the labelled dual-alias display/search contract on 2026-07-30.
Supersedes:
Superseded by:
Primary scope label: enhancement
Domain labels: identity, migration, search, cards
Target phase: Foundation
Authority: [Decision 005](../decisions/005-user-facing-identifiers.md),
[Decision 017](../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 020](../decisions/020-legacy-identifiers-and-compact-file-locators.md);
owning [Plan 15](../exec-plans/active/15-identifiers-and-qr.md),
[Plan 07](../exec-plans/active/07-profile-quality-centre-operations.md),
[Plan 12](../exec-plans/active/12-schema-foundation-and-reconciliation.md)
Implementation gate: Opened 2026-07-30 after Decision 005 ratification, Decisions 017/020 acceptance and Product display/search approval.

## Outcome

Users search members, families, sevadars by readable stable refs. UUIDv7 stay merge-safe internal identity.

## Authority

- Decision 005 = ratified internal/ref contract.
- Decision 017 = accepted site/namespace alias scope.
- Decision 020 = accepted external-alias storage and labelled dual-alias display/search contract.
- Product-approved display/search precedence is recorded in Decision 020.

## Implementation Status

- Implemented today: provenance-rich external aliases, centre-namespaced human-ref
  allocation, exact centre-scoped resolver, and creation/fixture wiring. Existing
  UUID identifiers remain internal merge authority.
- Specified, not implemented: labelled frontend lookup/export and migration report
  evidence for every retained legacy source mapping.
- Evidence: `0034_identifier_aliases`, `test_identifiers.py`, full backend gates.
- Remaining blocker: implementation evidence, migration reconciliation and Plan 15 handoffs.

## Scope

- In: UUIDv7, new human refs, exact legacy aliases, scoped lookup/export.
- Out: identifier as authentication, silent alias rewriting, fabricated legacy values for new records.

## Contracts

- Ref format = prefix + Decision 005 immutable centre-code namespace + zero-padded
  sequence. Clone-resistant external centre registry issues one time-bounded signed
  writer lease/monotonic epoch per namespace. No allocation after expiry. Restore
  takeover waits prior lease expiry/revocation, increments epoch, fences old clone.
- Ref assignment transactional, concurrency-safe.
- Legacy numeric identifiers kept only as explicit aliases.
- Legacy Sangat/Sevadar integer values + state-prefixed card codes kept exact as string external aliases. Observed width preserved, not assumed schema constraint.
- Card codes keep original state prefix even if profile later move between centres.
- UUID/ref aliases stay after merge, searchable only within policy.
- Refs never authenticate or authorise request.
- Migrated records expose preserved v1 values + new refs as separately labelled aliases. New records get no fabricated legacy value.

## Acceptance

- [ ] Create, lookup, export, merge tests cover refs.
- [ ] Two writable DBs cannot allocate same centre sequence: overlapping lease/epoch
  rejects, cloned DB read-only, restore takeover fences old writer before allocation.
- [ ] Centre code retirement + collision policy tested.
- [ ] UUIDv7 generation + index/query behaviour measured after Python 3.14 migration.
- [ ] UI/search/export tests prove approved primary display + exact lookup for both legacy and new aliases.
- [ ] Storage-model migration proves no leading-zero/provenance loss, and rollback.

## Test First

- Fail on migrated identifier losing width, namespace or source provenance.
- Fail when same raw value from two centres resolves without namespace.
- Fail when UI/export labels new ref as legacy card/ID value.
- Fail before all implementation-gate approvals exist.

## Implementation Plan

1. Authority package: ratify Decision 005, accept Decisions 017/020, record Product
   display/search approval. No production files; evidence in decision/spec PR.
2. Plan 15 alias package: owned `app/models/identifier_alias.py`,
   `app/services/identifiers.py`, migration/API/client/tests; no-touch auth, site-
   placement, card-batch tables. First red `uv run --env-file .env.test pytest
   app/tests/test_identifiers.py -q`; expected width/namespace/provenance failures.
3. Plan 15 QR package: owned `app/models/qr_credential.py`, resolver service/routes/
   tests; no physical-card schema. First red `uv run --env-file .env.test pytest
   app/tests/test_qr_credentials.py -q`; expected scope/revocation/replay failures.
4. Plans 07/12 consume schema: add labelled UI/search/export and integrity sweep only;
   evidence = browser lookup/export, migration counts/collisions and rollback report.

## Verification

- Targeted: Plan 15 exact commands above; zero loss/collision/unscoped resolution.
- Broader: `.env.test` migration/full backend gates, frontend lint/type/test/build,
  API client generation and two-centre scope matrix.
- Independent QA: migrated/new records, existing-card lookup.

## Recovery

Forward migration preserves original raw values + mapping provenance. Rollback restores previous read path without deleting aliases or reissuing cards.

## Final Evidence

Decision disposition, migration counts/collisions, commands/results, QA report, changed files, residual risks, skipped checks.
