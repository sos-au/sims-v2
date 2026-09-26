# SECRET_KEY Removal Plan

**Status:** DRAFT — awaiting owner approval  
**Author:** uk (via investigation agent)  
**Date:** 2026-09-25  
**Branch:** `fix/id-card-workflow-rectification` (same worktree)  
**Base:** current working tree state  

---

## 1. Problem Statement

`SECRET_KEY` is used across 8 service files, 2 startup files, and 1 infrastructure file to HMAC-digest or Fernet-encrypt values that do not require keyed cryptography. The QR token digest was already changed to an identity function (`qr_credentials.py:digest_token()` returns the token as-is). The remaining SECRET_KEY consumers apply the same unnecessary pattern to bearer tokens, print batch snapshots, MFA recovery codes, audit digests, and purge references. None of these require a keyed hash — plain SHA256 or raw storage achieves the same goal without the deployment complexity of managing a secret.

## 2. Scope

Code-only changes. No Alembic migrations. No data migration scripts. No references to `legacy_data/` directory. No changes to migration file `0054_qr_credentials.py` (owner decision: leave as-is). The `migrate_legacy.py` script already stores raw tokens (line 733: `token_digest=qr`).

Data recovery for already-migrated centres (Melbourne) is a separate operational activity handled outside this plan.

When committing is approved, use `/caveman-commit`. UI changes must use `/impeccable`. No commits (local or remote) until the owner has tested and validated all changes. Follow all guardrails in `AGENTS.md` and `REPO_GOVERNANCE.md`.

---

## 3. Files Changed — Complete Manifest

### 3.1 Service files (crypto removal)

| # | File | What changes |
|---|------|-------------|
| 1 | `apps/backend/app/services/id_card_paper_print.py` | Remove Fernet encrypt/decrypt; store and read raw QR tokens |
| 2 | `apps/backend/app/services/temporary_subject.py` | Remove `_bearer_digest`, `_operation_cipher`, encrypt/decrypt; store raw tokens |
| 3 | `apps/backend/app/services/mfa_totp.py` | Remove HMAC from `_hash_recovery_code`; use plain SHA256 |
| 4 | `apps/backend/app/services/attendance_reconciliation.py` | Remove HMAC from `_purged_digest`; use plain SHA256 |
| 5 | `apps/backend/app/api/routes/sevadars.py` | Remove HMAC from `_RESOURCE_DIGEST_KEY`; use plain SHA256 |
| 6 | `apps/backend/app/fixtures.py` | Store raw QR code as `external_id` instead of HMAC digest |
| 7 | `apps/backend/app/legacy_migration/stages/cards.py` | Remove HMAC from `_card_number_reference`; use plain SHA256 |

### 3.2 Configuration and startup files (SECRET_KEY removal)

| # | File | What changes |
|---|------|-------------|
| 8 | `apps/backend/app/core/config.py` | Remove `SECRET_KEY` field and `validate_production_secret` logic for it |
| 9 | `apps/backend/run_backend.py` | Remove `prepare_secret()`, `.secret-key` file generation, and SECRET_KEY env validation |
| 10 | `apps/backend/app/server_backup.py` | Remove `SIMS_SECRET_KEY` preservation logic |
| 11 | `docker-compose.yml` | Remove `SECRET_KEY: local-development-only` env var |

### 3.3 Test files

| # | File | What changes |
|---|------|-------------|
| 12 | `apps/backend/app/tests/test_id_card_paper_print.py` | Update tests that reference `_decrypt_qr_token` (lines 51, 298, 511, 567, 643) |
| 13 | `apps/backend/app/tests/test_test_isolation.py` | Remove/update SECRET_KEY test at line 119 |
| 14 | Any other test file referencing SECRET_KEY | Search and update |

### 3.4 Files NOT changed

| File | Reason |
|------|--------|
| `apps/backend/app/alembic/versions/0054_qr_credentials.py` | Owner decision: leave as-is. Already run on Melbourne; runs on empty data for new centres. |
| `apps/backend/app/services/qr_credentials.py` | Already done — `digest_token()` is the identity function. No SECRET_KEY import. |
| Any file in `legacy_data/` | Out of scope — read-only, separate operational concern. |
| Any Alembic migration file (new) | No new migrations. This is a logic-only change. |

---

## 4. Detailed Changes Per File

### 4.1 `id_card_paper_print.py` — Remove Fernet encryption of QR tokens

**Current state (lines 112–133):**
- `_qr_token_cipher()` → builds Fernet key from `SHA256(SECRET_KEY)`
- `_encrypt_qr_token(token)` → Fernet-encrypts the QR token
- `_decrypt_qr_token(ciphertext)` → Fernet-decrypts
- `qr_payload_from_snapshot(ciphertext)` → decrypts then wraps in `check_in_url()`

**Change:**
- Delete `_qr_token_cipher()`, `_encrypt_qr_token()`, `_decrypt_qr_token()`
- Replace `qr_payload_from_snapshot(ciphertext)` → `qr_payload_from_snapshot(token)`: just call `check_in_url(token)` directly
- Remove `import hashlib`, `from base64 import urlsafe_b64encode`, `from cryptography.fernet import Fernet` (if no other uses remain)
- Remove `from app.core.config import settings` (if no other uses remain)

**Callers to update:**
- **Line 597** (`persist_print_batch`): currently calls `_encrypt_qr_token(token)` to store into `qr_token_ciphertext`. Change to store the raw token directly: `qr_token_ciphertext=token`
- **Line 425** (batch re-download): currently calls `_decrypt_qr_token()`. Change to use the value directly (it is now plaintext).
- **`apps/backend/app/api/routes/id_cards.py` line 494**: calls `qr_payload_from_snapshot()`. No change needed — the function signature stays the same, only the internals simplify.

**Column note:** `IdCardBatchItem.qr_token_ciphertext` (model at `id_card.py:308`, `String(512)`, nullable) keeps its column name. No schema change. It now stores plaintext instead of ciphertext. The column name is cosmetic — renaming it would require an Alembic migration, which is out of scope.

### 4.2 `temporary_subject.py` — Remove bearer token HMAC and Fernet encryption

**Current state (lines 56–76):**
- `_bearer_digest(token)` → `HMAC(SECRET_KEY, token, SHA256).hexdigest()`
- `_legacy_bearer_digest(token)` → `SHA256(token).hexdigest()` (no SECRET_KEY)
- `_operation_cipher()` → `Fernet(b64encode(SHA256(SECRET_KEY)))`
- `_encrypt_operation_token(token)` → Fernet encrypt
- `_decrypt_operation_token(ciphertext)` → Fernet decrypt

**Change:**
- `_bearer_digest(token)` → return `token` (identity function, same pattern as `qr_credentials.py:digest_token()`)
- Delete `_legacy_bearer_digest(token)` — no longer needed when `_bearer_digest` returns raw token
- Delete `_operation_cipher()`, `_encrypt_operation_token()`, `_decrypt_operation_token()`
- Remove `from cryptography.fernet import Fernet`, `from base64 import urlsafe_b64encode` (if no other uses)
- Remove `from app.core.config import settings` (if no other uses)

**Callers to update (all within `temporary_subject.py`):**

- **Line 250:** `operation_digest = _bearer_digest(operation_key)` → now stores raw `operation_key`
- **Line 251:** `operation_legacy_digest = _legacy_bearer_digest(operation_key)` → delete this line
- **Line 262:** `payload_hash = _bearer_digest(payload)` → now stores raw `payload`
- **Line 263:** `legacy_payload_hash = _legacy_bearer_digest(payload)` → delete this line
- **Lines 273–274:** same pattern for `legacy_payload` — remove legacy digest
- **Line 367:** `bearer_digest=_bearer_digest(bearer)` → stores raw bearer
- **Line 372:** `bearer_nonce_digest=_bearer_digest(bearer)` → stores raw bearer
- **Line 466:** `"bearer_token_ciphertext": _encrypt_operation_token(bearer)` → store raw: `"bearer_token_ciphertext": bearer`
- **Line 111:** `bearer_token=_decrypt_operation_token(result["bearer_token_ciphertext"])` → read raw: `bearer_token=result["bearer_token_ciphertext"]`
- **Lines 527–531:** `digest = _bearer_digest(bearer_token)` then `TemporaryCardAssignment.bearer_digest.in_((digest, legacy_digest))` → simplify to `TemporaryCardAssignment.bearer_digest == bearer_token` (no more dual-lookup)
- **Lines 578–586:** same dual-lookup pattern → simplify to direct equality

**Database column note:** `TemporaryCardAssignment.bearer_digest` column keeps its name. `TemporaryCardOperation.idempotency_key_digest` and `payload_hash` columns keep their names. No schema changes. This workflow is not yet in use by operators — no existing data to worry about.

### 4.3 `mfa_totp.py` — Remove HMAC from recovery code hashing

**Current state (lines 72–77):**
```python
def _hash_recovery_code(code: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
```

**Change:**
```python
def _hash_recovery_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()
```

- Remove `import hmac`
- Remove `from app.core.config import settings` (if no other uses remain)
- Keep `import hashlib` — still needed for SHA256

**Impact:** No users have enrolled in MFA. No existing recovery codes in the database. Zero impact.

### 4.4 `attendance_reconciliation.py` — Remove HMAC from purge digest

**Current state (lines 95–97):**
```python
def _purged_digest(scope: str, value: str) -> str:
    message = f"{scope}:{value}".encode("utf-8")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256).hexdigest()
```

**Change:**
```python
def _purged_digest(scope: str, value: str) -> str:
    message = f"{scope}:{value}".encode("utf-8")
    return hashlib.sha256(message).hexdigest()
```

- Remove `import hmac`
- Remove `from app.core.config import settings` (if no other uses remain)
- Keep `import hashlib` — still needed

**Callers (all within `attendance_reconciliation.py`):** lines 1740, 1833, 1836, 1840, 1844, 1845, 1862, 1863, 1866, 1869, 1911. No caller changes needed — function signature is unchanged.

**Impact:** Existing purged-data digests in the database will no longer match if re-computed. This is acceptable because purged data references are irreversible one-way markers — they are never looked up or verified, only stored for audit provenance.

### 4.5 `sevadars.py` — Remove HMAC from resource audit digest

**Current state (lines 178–182):**
```python
_RESOURCE_DIGEST_KEY = hmac.new(
    settings.SECRET_KEY.encode("utf-8"),
    b"sims-audit-resource-digest-v1",
    hashlib.sha256,
).digest()
```

Then used at line 197:
```python
digest = hmac.new(_RESOURCE_DIGEST_KEY, digestmod=hashlib.sha256)
```

**Change:**
- Delete `_RESOURCE_DIGEST_KEY` module-level constant
- Change `_resource_digest()` (line 185) to use plain SHA256:
  ```python
  digest = hashlib.sha256()
  ```
  The rest of the function (feeding rows into the digest) stays the same — just remove the HMAC wrapper.
- Remove `import hmac`
- Remove `from app.core.config import settings` (if no other uses remain in this file)

**Impact:** Audit resource digests are informational checksums. Existing values will differ if re-computed, but they serve as point-in-time snapshots, not lookup keys.

### 4.6 `fixtures.py` — Store raw QR code instead of HMAC digest

**Current state (lines 1486–1490):**
```python
or hmac.new(
    settings.SECRET_KEY.encode("utf-8"),
    raw_qr_code.encode("utf-8"),
    hashlib.sha256,
).hexdigest()
```

**Change:** Replace the HMAC block with just `raw_qr_code`. The surrounding logic already has `card_number` as the primary case; the HMAC was the fallback for `CARD_CODE_DIGEST` identifier type. Change to:
```python
external_id=(
    card_number
    or raw_qr_code
),
```

- Remove `import hmac` (if no other uses remain in file)
- Remove `from app.core.config import settings` (if no other uses remain)

**Impact:** Dev-only fixture seeding. No production impact.

### 4.7 `legacy_migration/stages/cards.py` — Remove HMAC from card number reference

**Current state (lines 172–177):**
```python
digest = hmac.new(
    settings.SECRET_KEY.encode("utf-8"),
    str(value).encode("utf-8"),
    hashlib.sha256,
).hexdigest()
return f"legacy-card:{source_id}:keyed-sha256:{digest}"
```

**Change:**
```python
digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
return f"legacy-card:{source_id}:sha256:{digest}"
```

Note the provenance string changes from `keyed-sha256` to `sha256` to reflect the actual algorithm.

- Remove `import hmac`
- Remove `from app.core.config import settings` (if no other uses remain)
- Keep `import hashlib`

**Impact:** This function produces audit provenance strings for card migration events. New migrations will produce `sha256` provenance strings. Existing `keyed-sha256` strings in Melbourne's database remain valid audit records — they are never re-verified or looked up by this hash.

### 4.8 `config.py` — Remove SECRET_KEY from Settings

**Current state:**
- Line 31: `SECRET_KEY: str = "change-me"`
- Lines 65–74: validation logic that rejects weak secrets in production

**Change:**
- Delete `SECRET_KEY: str = "change-me"` from the `Settings` class
- Remove all SECRET_KEY validation from `validate_production_secret()` (lines 65–74). The validator method itself may stay if it still validates `PUBLIC_APP_ORIGIN` — just remove the SECRET_KEY portion.
- Remove `_has_repeated_block()` helper if it is only used by the SECRET_KEY validation

### 4.9 `run_backend.py` — Remove secret generation and validation

**Current state:**
- Lines 113–128 (inside `prepare_frozen_startup()`): generates `.secret-key` file, sets `SECRET_KEY` env var, validates strength
- Lines 204–221 (`prepare_secret()` function): same pattern for non-frozen startup

**Change:**
- In `prepare_frozen_startup()`: remove lines 113–128 (the secret_file / SECRET_KEY block)
- Delete `prepare_secret()` function entirely (lines 204–221)
- Remove any calls to `prepare_secret()` elsewhere in the file
- Remove `import secrets` if no other uses remain

### 4.10 `server_backup.py` — Remove SIMS_SECRET_KEY handling

**Current state (lines 689–696):** During backup restore, preserves the `SIMS_SECRET_KEY` value from the environment file.

**Change:** Remove the `SIMS_SECRET_KEY` preservation block. The backup/restore logic should skip this variable since it no longer exists.

Search for all occurrences of `SIMS_SECRET_KEY` in this file and remove the handling.

### 4.11 `docker-compose.yml` — Remove SECRET_KEY env var

**Current state (line 14):** `SECRET_KEY: local-development-only`

**Change:** Delete this line from the environment section.

### 4.12 Test files

**`test_id_card_paper_print.py`:** Lines 51, 298, 511, 567, 643 reference `_decrypt_qr_token`. Since encryption is removed, these tests should:
- Remove imports of `_decrypt_qr_token` and `_encrypt_qr_token`
- Assert against the raw token value directly instead of decrypting

**`test_test_isolation.py`:** Line 119 tests `Settings(APP_ENV="production", SECRET_KEY=...)`. Remove this test case or update it to reflect that SECRET_KEY no longer exists.

**General:** Run `grep -r SECRET_KEY apps/backend/app/tests/` and update every reference.

### 4.13 Also revert: `test_qr_credential_migration.py`

This file was modified by the implementing agent to test the now-deleted migration 0135. Run:
```
git checkout -- apps/backend/app/tests/test_qr_credential_migration.py
```
(After removing `.git/index.lock` if it still exists.)

---

## 5. Import Cleanup

After removing all SECRET_KEY consumers, sweep each changed file for now-unused imports:

| Import | Remove from |
|--------|-------------|
| `import hmac` | `mfa_totp.py`, `attendance_reconciliation.py`, `sevadars.py`, `fixtures.py`, `cards.py` |
| `from cryptography.fernet import Fernet` | `id_card_paper_print.py`, `temporary_subject.py` |
| `from base64 import urlsafe_b64encode` | `id_card_paper_print.py`, `temporary_subject.py` |
| `from app.core.config import settings` | All 7 service files (verify each — some may import `settings` for other reasons) |
| `import hashlib` | Keep where SHA256 is still used; remove only if truly unused |
| `import secrets` | `run_backend.py` — verify no other uses |

**Important:** Before removing `from app.core.config import settings`, check if the file uses `settings` for anything other than `SECRET_KEY`. For example, `id_card_paper_print.py` may use `settings.PUBLIC_APP_ORIGIN` — in that case, keep the import.

---

## 6. What This Plan Does NOT Do

- **No Alembic migrations.** Column names like `qr_token_ciphertext`, `bearer_digest`, `token_digest` keep their names. The names are cosmetic. Renaming columns would require migrations, which is out of scope.
- **No data migration.** Existing HMAC digests and ciphertexts in Melbourne's database are a separate operational concern. This plan only changes how the code generates and reads values going forward.
- **No changes to `legacy_data/` directory.** Read-only, out of scope.
- **No changes to migration `0054_qr_credentials.py`.** Owner decision: leave as-is.
- **No changes to `qr_credentials.py`.** Already done — `digest_token()` is the identity function.
- **No changes to `migrate_legacy.py`.** Already stores raw tokens at line 733.
- **No changes to Caddy configuration.** Legacy QR URL redirects work correctly.

---

## 7. Verification Checklist

After implementation, verify:

1. `grep -r "SECRET_KEY" apps/backend/` returns zero hits outside of:
   - `0054_qr_credentials.py` (left as-is per owner decision)
   - Any inline comments explaining the removal (if added)
2. `grep -r "from cryptography.fernet import Fernet" apps/backend/` returns zero hits
3. `grep -r "import hmac" apps/backend/app/services/` returns zero hits
4. `grep -r "import hmac" apps/backend/app/api/` returns zero hits
5. `grep -r "import hmac" apps/backend/app/fixtures.py` returns zero hits
6. `grep -r "import hmac" apps/backend/app/legacy_migration/` returns zero hits
7. `docker-compose.yml` has no `SECRET_KEY` line
8. `ruff check` passes on all changed files
9. `ruff format` passes on all changed files
10. `pytest` passes — run the full backend test suite
11. No new Alembic migration files created
12. No references to `legacy_data/` directory added

---

## 8. Commit Strategy

This is a single logical change. When the owner approves, commit all changes together as one commit via `/caveman-commit` with a message like:

```
Remove SECRET_KEY encryption from all services

SECRET_KEY was used to HMAC-digest and Fernet-encrypt values
(QR tokens, bearer tokens, recovery codes, audit digests) that
do not require keyed cryptography. Replace with plain SHA256
where a one-way hash is needed, or store raw values where no
hashing is needed. Remove SECRET_KEY from configuration,
startup validation, and Docker environment.
```

UI changes (if any arise) must use `/impeccable`.

---

## 9. Risk Assessment

| Risk | Mitigation |
|------|-----------|
| Existing HMAC digests in Melbourne DB won't match new lookups | `qr_credentials.py` already handles this (identity function). `temporary_subject.py` has no live data. Purge and audit digests are write-only, never looked up. |
| MFA recovery codes break | No users enrolled. Zero impact. |
| Print batch snapshots with Fernet ciphertext | No cards have been printed yet, so no encrypted `qr_token_ciphertext` values exist. No fallback needed. If any old batch rows exist, they can be re-created. |
| `_card_number_reference` provenance strings change format | New migrations produce `sha256:` prefix. Old `keyed-sha256:` strings are valid audit records, never re-verified. |
| `0054_qr_credentials.py` still imports SECRET_KEY | Left as-is per owner decision. On new centres, runs against empty tables. On Melbourne, already executed. |

