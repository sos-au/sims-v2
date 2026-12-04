# Decision 020: Legacy Identifiers and Compact File Locators

Status: Accepted
Date: 2026-07-27
Owner: Lead developer
Approvers: Product, Migration, Security, QA
Amends: Decision 005 (effective only if this record is Accepted)
Related: Decisions 011 and 017
Superseded in part by: Decision 040 (2026-11-08)
Approval evidence: User accepted the provenance-rich external-alias amendment and labelled dual-alias display/search precedence on 2026-07-30.

## Decision Requested

Keep SIMS v1 user-facing IDs. Kill manual file naming + orphan problems. No overlong storage object names.

## Verified v1 Behaviour

- Sangat `Person.id` = Django `BigAutoField`. Model no enforce five-digit width.
- Sevadar `id` = auto-increment PK. Model no enforce four-digit width.
- Card ID = Australian state prefix + Sevadar ID. Mapping now has `NSW -> 2`, `VIC -> 3`.
- V1 export/photo names use readable Sevadar IDs + names → manual rename, stale-file coupling.

## Identifier Migration Contract

- Keep exact observed v1 values as immutable external aliases. Include leading zeroes, odd values.
- Store raw legacy values as strings in external-ID table, even when numeric-looking. Stops loss of formatting + provenance.
- Keep exact legacy card code + prefix. No regenerate from person current centre after migration or centre transfer.
- New UUID/UUIDv7 identity stay merge authority + internal FK value.
- Human refs like `SGT-MEL-012345`, `SVD-MEL-0123` = separate aliases only. They
  never overwrite legacy integer/card values. Neither new nor legacy aliases
  authenticate or authorise requests.
- v1 sevadar `SVD` sequence = v1 sevadar number, padded to six digits: v1 `1020` →
  `SVD-<CODE>-001020`. Sevadar counter set first to at least highest v1 number, so
  refs made in v2 come after it. Existing refs never change. v1 number not a whole
  number 1–999999, or ref already held by another record → run stops, error names
  the v1 number. See Decision 040 ruling 6.
- Keep source system, entity type, source row, namespace, migration run, confidence for every imported alias.
- ID-card records link preserved card code, current profile, template, QR token history.

## Approved Display/Search Contract

Product approved the following precedence on 2026-07-30:

- migrated records keep exact v1 integer/card values as visible searchable aliases;
- new centre-namespaced refs stay separate aliases, never overwrite or authenticate legacy values;
- new records get new ref, no fabricated legacy identifier;
- UI + exports label identifier type/source so operators know which value they use.

Spec 16 and identifier schema work may proceed against this external-alias-table
amendment to Decision 005.

## File Locator Contract

- Storage object names server-generated. Never depend on original names.
- Full UUID file locators fine: 36 chars not excessive for private storage key, and current `storage_key` allows 500 chars.
- Deployment with strict path/filename limit: keep full `file_uuid` in DB, add separate 128-bit random URL-safe `blob_locator`, ~22 chars. Never truncate UUIDs to shorten.
- Recommended object key: `{entity_uuid}/{document_type}/{blob_locator}.{canonical_ext}`.
- Readable download names generated separately, e.g. `SVD-0123-wwcc-v02.pdf`. Presentation metadata, not storage identity.

## File Slot and Version Contract

- Document slot IDs `(entity, document_type)`, points to one active file version. Exception: document type explicitly allows multiple active files.
- Each replacement makes new file version. Old version becomes `SUPERSEDED`, no overwrite, no silent rename.
- Upload uses pending/staged state, transactionally finalises metadata, then runs bounded orphan reconciliation for failed uploads.
- Same-name upload never makes unexplained active duplicate. UI offers replace, add version, or add another permitted document — explicit.

## Acceptance Evidence

- Migration report proves every source ID/card code has one preserved alias or reviewed collision/quarantine outcome.
- Two centres can keep same integer value, no internal UUID collision.
- Replacing document leaves one active slot, full version history, no untracked blob.
- Storage locator length, entropy, collision, path-safety tests pass.
