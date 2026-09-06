# Task 7 implementation report

## Delivered

- Added the sevadar migration stage with deterministic source-PK IDs.
- Migrated mapped sevadar fields, source-person relationships, emergency contacts, reviewed languages and media references.
- Generated the legacy displayed identifier with the `3` prefix and four-digit source ID padding.
- Stored only QR digests through the existing QR digest service. Global digest and displayed-identifier collisions are preflight blockers.
- Added deterministic legacy external aliases and collision checks.
- Added stage runner, source ledger, reconciliation and media-reference integration.
- Added the reviewed Hindi language mapping. Unmapped language rows create stable blocking issues and support exact archive decisions.

## Verification

Commands were run from `apps/backend` with `.env.test` loaded:

```text
uv run pytest tests/test_legacy_migration_sevadars.py -q
3 passed

uv run pytest tests/test_legacy_migration_people.py tests/test_legacy_migration_mappings.py -q
17 passed

uv run pytest tests/test_legacy_migration_contract.py tests/test_legacy_migration_source.py tests/test_legacy_migration_ledger.py -q
29 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/context.py app/legacy_migration/runner.py tests/test_legacy_migration_sevadars.py
passed
```

The focused tests cover deterministic projections, digest-only QR storage, duplicate global digest blocking, legacy aliases, Hindi language migration, unknown language blocking, emergency contact projection and media reference registration.

## Limitations

- The repository has no separate QR credential API test module in the migration test set. Existing QR service behaviour is reused without modification.
- The checked-in synthetic source contains one missing photo and one unmapped language, so the rehearsal result is intentionally `BLOCKED`; no blocked target is published.
- Full CI validation remains the lead agent's responsibility.

## Review-fix verification

The review corrections now scan both the sevadar language link table and the archived free-text language field, use a bounded preflight row pass, populate and seal `MediaLedger` through `write_ledgers`, register photo references before row disposition handling, and resolve contact relationships only through reviewed `codes.v1.json` mappings. The live `is_initiated` projection was removed because `fields.v1.json` archives that source field.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/context.py app/legacy_migration/runner.py
passed

uv run python -c 'from app.legacy_migration.mappings import MappingBundle; b=MappingBundle.load(); print(b.code("Language", "HIN", "language", "code"), b.code("ContactRelationship", "PARENT", "emergency_contact", "relationship"))'
hindi PARENT
```
