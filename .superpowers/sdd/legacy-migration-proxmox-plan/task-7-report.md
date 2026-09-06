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

## Review round 3 verification

Round 3 corrections now project every reviewed free-text language value with deduplicated links, reject unknown contact relationship source IDs without description fallback, and require reviewed emergency-contact and sevadar audit-time transforms. The runner adds source/target sevadar and QR count gates plus a one-owner digest gate before candidate sealing. Media references remain `REVIEW` until a later media stage verifies bytes. Candidate evidence records the destination-owned `settings.SECRET_KEY` HMAC contract and key fingerprint. Empty media inventories now seal as valid ledgers.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py app/legacy_migration/ledger.py
passed

uv run python -c 'from app.legacy_migration.ledger import MediaLedger; ledger=MediaLedger(expected_sources=[]); ledger.seal(); print("empty media ledger sealed")'
empty media ledger sealed
```

## Review round 4 verification

Round 4 corrections match decisions through validated source identity fields or the explicit language issue ID, restore emergency-contact primary semantics, pass relationship foreign keys to the reviewed mapping unchanged, and require a destination-owned QR digest-key fingerprint before candidate sealing.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py
passed

set -a; source .env.test; set +a; uv run python -c 'from app.legacy_migration.runner import _qr_digest_key_fingerprint, _verify_destination_qr_digest_key; actual = _qr_digest_key_fingerprint(); assert _verify_destination_qr_digest_key(actual) == actual; print("destination QR fingerprint gate passed")'
destination QR fingerprint gate passed
```

## Review round 5 verification

Round 5 corrections declare reviewed person and free-text language transforms, use the manifest's no-follow file hashing path for photos, and reconcile each source QR digest to exactly one active legacy credential owned by the deterministic sevadar and its Sangat centre.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py
passed
```

## Review round 6 verification

Round 6 corrections quarantine contact rows with non-blank phone or relationship data but no name, share the preflight row limit with decision discovery, and bound language input length and item count before parsing.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py
set -a; source .env.test; set +a; uv run python - <<'PY'
import json
from app.legacy_migration.mappings import MappingError
from app.legacy_migration.stages.sevadars import _MAX_LANGUAGE_INPUT_LENGTH, _MAX_LANGUAGE_VALUES, _language_values
for value in ('x' * (_MAX_LANGUAGE_INPUT_LENGTH + 1), json.dumps(['x'] * (_MAX_LANGUAGE_VALUES + 1))):
    try:
        _language_values(value)
    except MappingError:
        continue
    raise AssertionError('unbounded language input accepted')
print('language input bounds passed')
PY

language input bounds passed
```

## Review round 7 verification

Round 7 corrections convert oversized free-text language inputs into stable `LANGUAGE_MAPPING_INVALID` row issues and canonicalise backslash media references to one slash form in both the stage and media ledger.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py
passed

set -a; source .env.test; set +a; uv run python - <<'PY'
from pathlib import Path
import sqlite3
from tests.helpers.legacy_database import build_legacy_database
from app.legacy_migration.mappings import MappingBundle
from app.legacy_migration.runner import _canonical_media_path
from app.legacy_migration.stages.sevadars import sevadars_decision_issues
root = Path('.debug-round7')
fixture = build_legacy_database(root / 'source')
with sqlite3.connect(fixture.database_path) as connection:
    connection.execute('UPDATE sevamgmt_sevadar SET other_languages = ? WHERE id = 600', ('x' * 4097,))
    connection.commit()
with sqlite3.connect(fixture.database_path) as source:
    source.row_factory = sqlite3.Row
    issues = sevadars_decision_issues(source, MappingBundle.load(source_connection=source))
assert any(issue.source.source_primary_key == 600 for issue in issues)
assert _canonical_media_path(r'photos\\600.bin') == 'photos/600.bin'
print('bounded language issue and canonical media path passed')
PY
bounded language issue and canonical media path passed
```

## Review round 8 verification

Round 8 corrections add reviewed ENG, HIN and PUN language mappings, preserve approved ARCHIVE handling for oversized language values before preflight quarantine, and reject publication whenever the sealed media ledger still contains a REVIEW entry.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py
passed

MappingBundle language smoke
english hindi punjabi

Oversized language ARCHIVE and media REVIEW gate smoke
passed
```

## Review round 9 verification

Round 9 changes unresolved media REVIEW handling from a failed runtime exception to a blocked run with a rewritten BLOCKED final report. Candidate sealing and publication remain unreachable.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/runner.py
passed
uv run python - <<'PY' (MediaLedger REVIEW gate)
media REVIEW produces blocked gate
```

## Review round 10 verification

Round 10 keeps deferred sevadar photos in the MediaLedger with `REVIEW` disposition. The sevadar stage no longer adds photo review or missing-media issues to its sticky stage issue list; the media/final gate owns the blocked run state. Blank optional emergency-contact relationship IDs now map to `None`, while unknown nonblank IDs still fail the reviewed code lookup.

```text
uv run pytest tests/test_legacy_migration_sevadars.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q
20 passed

uv run python -m py_compile app/legacy_migration/stages/sevadars.py app/legacy_migration/runner.py
passed

blank optional relationship and deferred media gate passed
```
