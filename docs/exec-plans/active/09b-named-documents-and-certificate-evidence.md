# Named Documents and Certificate Evidence

Status: Review
Owner: Lead developer
Approvers: Product, Security, Privacy, Operations, QA
Date: 2026-08-06
Authority/spec: [Spec 05](../../product-specs/05-documents-certificates-id-cards.md),
[Decision 011](../../decisions/011-media-storage-and-headshot-contract.md),
[Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 020](../../decisions/020-legacy-identifiers-and-compact-file-locators.md);
PAR-006, PAR-017, ENH-005 in [parity register](../../parity/v1-v2-register.md)
Scope label: parity/security
Approval evidence: Product approved Plan 09b on 2026-08-07 (chat), including
catalogue model (admin-configured + optional stable codes), certificate
File-first evidence (replace `document_url`, same as sevadar documents), and
presentation pattern `SVD-{number}-{typecode}-v{NN}.{ext}` on single download
(UUID storage keys). Document/certificate **bulk zip export deferred**
2026-08-07 (Product: more useful later for photos/QR / Badgy than for docs).
Feature branch history (original Plan 200 naming; retained for audit):
`feat/plan200-named-documents-certificate-evidence`
Package 1 first-red (2026-08-07):
`uv run --env-file .env.test pytest app/tests/test_document_versions.py
app/tests/test_document_ingest.py -q` → 5 failed, 2 passed (pre-implementation).

## Purpose

Close the Spec 05 document/certificate evidence gaps that Plan 08 Package 2
left unfinished while ID-card work (2a / 2b-paper) advanced:

1. Centre-configurable **named document requirements** (required/optional,
  expiry/review/waiver, checklist) — ENH-005.
2. **Document slot/version lifecycle** (replace without unexplained duplicates;
  soft-delete + orphan cleanup discipline) — PAR-017 remainder.
3. **Certificate scans as protected uploads** through the `File` store (not a
  free-text `document_url`) — PAR-006.
4. Stronger **ingest validation** (MIME sniffing, size/page bounds) and
  **protected-read audit evidence** for document/certificate files.
5. **Presentation filenames** on single-file download
  (`SVD-{number}-{typecode}-v{NN}.{ext}`) so UI downloads are readable without
  renaming (Product 2026-08-07). Filtered bulk zip for docs/certs is **deferred**
  (same day): operator automation need is stronger for photos/QR (Badgy /
  Decision 021) than for named documents and certificate scans.

Does **not** own ID-card batch/print/Badgy (Plan 08 Package 2b), headshots
(Plan 08 Package 1), or generated report PDF provenance (Plan 08 Package 3).

## Gate

Plan is **Review**. Package 1 first-red recorded 2026-08-07. Review gate is the
protected-read audit handoff and independent QA. Any further package work needs
scoped approval; merge `origin/main` and pass local CI before each push.

Historical activation requirements (met):

1. Spec 05 remains Approved for the document/certificate acceptance rows this
   plan owns (see Packages below).
2. Plan 08 Package 1 storage/headshot contract accepted (already shipped).
3. ~~Named-type catalogue approach~~ — **decided 2026-08-07**: admin-configured
   types with optional stable codes (not a hard-coded national enum). See
   Decision Log.
4. ~~Certificate `document_url` vs `file_id`~~ — **decided 2026-08-07**: same
   path as sevadar documents — File-first `file_id` only; no long-lived dual
   authority with legacy URL strings. See Decision Log.

## Progress

- [x] Product confirmed named-type catalogue: admin-configured + optional stable
      codes (2026-08-07). Platform seed list may grow later; not a ship blocker.
- [x] Product confirmed certificate evidence: File-first like sevadar documents;
      replace `document_url` authority (no coexist dual path) (2026-08-07).
- [x] Product approved this plan (Draft → Approved) on 2026-08-07.
- [x] Status set Active; feature branch + Package 1 first-red recorded.
- [x] Package 1 done (merged PR #112): slots, codes, ingest, checklist/waiver.
- [x] Package 2 implemented on historical branch
      `feat/plan200-package2-certificate-evidence` (certificate `file_id`,
      evidence upload/serve, drop `document_url`).
- [x] Product confirmed presentation vs storage split: UUID storage keys stay;
      readable presentation names on single download (2026-08-07).
- [x] Product confirmed presentation pattern: `SVD-{number}-{typecode}-v{NN}.{ext}`
      only (no centre namespace) (2026-08-07).
- [x] Product deferred document/certificate filtered bulk zip export (2026-08-07);
      revisit with photo/QR automation (Badgy / Decision 021) if needed.
- [x] Package 3 done (presentation names on download + parity evidence) on
      historical branch `feat/plan200-package3-presentation-filenames`.
- [x] Protected document/certificate read audit GAP closed with Plan 10 handoff;
      `GET /files/{id}` records allowed and denied reads.
- [ ] Independent QA, rerun, handoff done.
- [x] Parity register: PAR-006 / PAR-017 / ENH-005 updated with Package 3
      evidence (QA disposition still open).

## Discoveries

- Historical first-red (2026-08-07) found centre-scoped
  `sevadar_document_type` (`is_required`) and
`POST /sevadars/{id}/documents` already exist; profile surfaces
`missing_required_documents` from active required types without uploads.
- `File` uses server storage keys
`{entity_id}/{document_type}/{file_uuid}.{ext}`; original filename is
metadata only (Decision 011).
- `GET /files/{id}` enforces centre + `sevadar.read` / `sangat.read` before
  streaming and records allowed/denied reads through the canonical audit writer.
- Before Package 1, `ingest_document` accepted size and extension only. Package 1
  now applies MIME sniffing, PDF page bounds and checksums; type-specific
  compression remains outside this plan.
- Before Package 2, `SevadarCertificate` stored `document_url` and had no
  certificate scan route through `File`. Package 2 now uses `file_id` and the
  protected file path; legacy URL migration remains a documented compatibility
  concern.
- Plan 08 Package 2 first-red named `test_document_versions.py` — that file
was never shipped; Package 2 delivered ID-card register (2a) and Paper Print
(2b-paper) instead. Document versioning + requirements remain open and are
**owned here** from 2026-08-06.
- Compliance report (Spec 10) already filters by `certificate_type.code`;
dashboard attention still defaults to WWCC — out of scope unless Product
expands attention selectors later.

## Decision Log


| Date       | Decision                                                                                                                                                                                              | Reason                                                                                                                                                                                    | Consequence                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-08-06 | Carve document/certificate evidence from Plan 08 Package 2 into Plan 09b.                                                                                                                               | Plan 08 Package 2 became ID-card-heavy; document versioning/requirements stalled.                                                                                                         | Plan 08 keeps media/card/report artefacts; Plan 09b owns named docs + cert scans.                                                                                                                                                                                                                                                                                                                                               |
| 2026-08-07 | **Catalogue model (Product):** admin-configured document (and certificate) types with **optional stable `code`**. Reject hard-coded national type enums in the application binary.                    | Spec 05 / ENH-005 centre checklists; cloud multi-centre deploy needs config-in-data; cross-centre reports need shared codes without forcing every centre’s local paperwork into one enum. | Types live in DB per centre; `code` unique per `(centre_id, code)` when set; display names editable. Platform/recommended codes may be seeded as data and grow over time (today only `WWCC` is product-known for certificates). Centre-local types may omit codes or use non-reportable local codes; multi-centre rollups use platform/reportable codes only. Align document types with existing certificate_type `code` pattern. |
| 2026-08-07 | **Certificate evidence (Product):** same path as sevadar documents — **File-first only**. Authority is `file_id` → protected `File`; do **not** coexist with `document_url` as a second live channel. | Avoid operator/security confusion; documents already rejected URL authority; API never wrote `document_url` for new work.                                                                 | Add `file_id` (nullable until scan uploaded); upload/replace/delete/serve via same ingest + `/files/{id}` authz as documents. Stop treating `document_url` as evidence; deprecate and drop (or leave unread until schema cleanup). Legacy imported URL strings are not served — operators re-upload (optional one-time blob→`File` import is out of scope unless Product later requests it).                                      |
| 2026-08-07 | **Presentation names (Product):** keep UUID storage keys; do **not** make physical object names match human names. Apply server-generated presentation names on **single-file download** (`Content-Disposition`). | Readable UI downloads without operator rename; coupling human names to storage recreates v1 rename/orphan pain (Decision 011 / 020). | Package 3 owns presentation filename generator + `Content-Disposition` on document/certificate `/files/{id}` (and attachment downloads). Raw bucket browse remains unsupported as an operator path. |
| 2026-08-07 | **Presentation pattern (Product):** Decision 020 example only — `{SVD}-{number}-{typecode}-v{NN}.{ext}` (e.g. `SVD-0123-wwcc-v02.pdf`). **No** centre namespace in the filename (`SVD-MEL-…` rejected for presentation names). | Matches accepted Decision 020 illustration; shorter offline names; centre already implied by authz scope. | Generator uses sevadar display number (zero-padded as stored/alias), lowercased type/certificate `code` (fallback: sanitized type name slug if code absent), zero-padded version `vNN`, canonical extension. |
| 2026-08-07 | **Defer document/certificate bulk zip export (Product).** | Primary offline/automation need is photos + QR for temp ID / Badgy-style packaging, not bulk named docs or cert scans. | Out of Plan 09b Package 3. Non-goal until Product reopens; photo/QR package naming stays Decision 021 / Plan 08 Badgy (or a later media-export plan). Single-download presentation names still ship. |


## Non-goals

- Badgy Print / print-result / distribution manifest (Plan 08 Package 2b-badgy).
- Filtered **bulk zip export** of sevadar documents / certificate scans
  (deferred 2026-08-07; revisit with photo/QR automation if Product reopens).
- Photo/QR bulk packaging and Badgy workstation filenames (Decision 021 /
  Plan 08 Package 2b-badgy — not Plan 09b).
- PVC eligibility / duplex paper profiles (Plan 22 / Spec 23).
- Mobile wallet (Plan 19).
- Hosted Azure/S3 adapters and malware-scanning SaaS (later Plan 08 milestones).
- Generic EXP-08 certificate/document list CSV (Spec 10 deferred until Product
names the list UI).
- Rewriting headshot crop/normalisation (Plan 08 Package 1).

## Context and Contracts

- Consume Plan 08 Package 1 `File` / storage / `GET /files/{id}` contract.
- Consume Plan 10 audit writer (`record_audit` / registry actions) for upload,
replace, delete, download/deny.
- Consume Plan 01 centre-scoped permissions; may add narrowly scoped document
manage/read permissions only if Product rejects reuse of
`document_type.manage` / `sevadar.read|write`.
- Plan 12 may add FK/integrity constraints after schema handoff; Plan 09b owns
document-version and certificate-file schema.
- Original filename never addresses blobs (Decision 011 / 020).

## Ordered Packages

### Package 1: Document slots, versions and ingest hardening

Prerequisite: Historical Plan approval and Active transition recorded; Plan 08
Package 1 storage contract accepted.

Allowed paths (historical package record; reconfirm only for approved reopened scope):
`app/models/sevadar_document.py`, `app/api/routes/sevadar_documents.py`,
`app/services/files.py` (`ingest_document` + helpers),
`apps/frontend/src/lib/sevadar-documents-api.ts`,
`apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`,
`apps/frontend/src/app/(app)/settings/document-types/page.tsx`;
new migration(s), `app/tests/test_document_versions.py`,
`app/tests/test_document_ingest.py`.

Outcomes:

- One active file per document slot unless type policy allows multiples;
replacement supersedes prior version (soft-delete + history), no unexplained
active duplicates.
- Ingest: MIME sniff from bytes, size bounds, PDF page bounds, checksum;
extension alone is insufficient.
- Document-type catalogue: optional stable `code` (Product 2026-08-07), plus
expiry/review/waiver fields as Spec 05 requires for checklist rules.
- Checklist API/UI: missing / present / expired / waived with next action.
- Audit: upload, replace, delete.

First red:
`uv run --env-file .env.test pytest app/tests/test_document_versions.py app/tests/test_document_ingest.py -q`

Handoff: migration head, OpenAPI, browser checklist evidence, orphan/cleanup
notes.

### Package 2: Certificate evidence as protected uploads

Prerequisite: Package 1.

Allowed paths:
`app/models/sevadar.py` (`SevadarCertificate`), sevadar certificate write paths
in `app/api/routes/sevadars.py`, `app/api/routes/files.py` (serve owner join),
certificate settings/UI, sevadar edit/profile cert UI;
new cert-scan upload route or shared document endpoint with entity type
`certificate`; tests `app/tests/test_certificate_evidence.py`.

Outcomes:

- Replace free-text `document_url` authority with `file_id` (or equivalent FK)
to protected `File`; migrate/ignore legacy URL strings per Product decision.
- Upload/replace/delete certificate scan with same authz + ingest rules.
- Serve only via authenticated `/files/{id}` with centre scope; UUID alone
cannot fetch.
- Audit: upload/download/deny/delete for certificate evidence.
- Close audit-registry GAP note for certificate/document protected reads when
evidence exists (coordinate Plan 10 coverage entry).

First red:
`uv run --env-file .env.test pytest app/tests/test_certificate_evidence.py -q`

Handoff: schema/API/client, authz matrix, migration of legacy `document_url`.

### Package 3: Presentation filenames + parity evidence pack

Prerequisite: Packages 1–2.

Allowed paths (illustrative): presentation-name helper under `app/services/`,
`app/api/routes/files.py` (`Content-Disposition` for document/certificate
files), focused tests; browser evidence for Packages 1–2 residual flows.

Outcomes:

- Server-generated **presentation filename**
`SVD-{number}-{typecode}-v{NN}.{ext}` (Product 2026-08-07; no centre in name);
original upload name stays optional display metadata only; storage key remains
server-owned UUID path (Decision 011 / 020).
- Single-file download / attachment sets `Content-Disposition` to the
presentation name for sevadar documents and certificate evidence.
- **Out of scope:** filtered bulk zip export (deferred Product 2026-08-07).
- Browser evidence for checklist, replace, cross-centre deny, certificate
download deny, presentation filename on download.
- Update Spec 05 acceptance rows owned by this plan; update PAR-006 / PAR-017 /
ENH-005 register rows.

First red / gate: focused browser harness +
`uv run --env-file .env.test pytest app/tests/test_document_versions.py app/tests/test_certificate_evidence.py app/tests/test_route_authz.py -q`

## Concrete Steps

1. Historical: obtain plan approval; set Status Approved then Active; open feature
   branch.
2. Historical: capture Package 1 first-red command/result.
3. For any reopened package, obtain scoped approval; merge main before each push;
   pass the full local CI gate.
4. Complete protected-read audit handoff through the Plan 10 registry.
5. Complete independent QA on an immutable SHA and update the parity register.

## Validation

- Disposable DB:
`uv run --env-file .env.test python -m app.cli verify-test-database`
- Backend: alembic head, package tests, full pytest with
`PYTEST_FAIL_ON_SKIP=1`, ruff, mypy, OpenAPI contract verify.
- Frontend: contract check, lint, typecheck, test, format, build.
- Docs: `validate_docs.py`, `validate_schema_refs.py`.
- Authz: cross-centre and missing-permission cases for upload and download.

## Recovery

Stop at package boundary. Migrations are forward-only; never renumber published
revisions. Soft-deleted files follow existing grace/orphan purge; do not hard-
delete audit lineage. Failed blob writes compensate-delete; failed pointer
updates retire unreferenced files.

## Artefacts and Interfaces

Migrations, OpenAPI/types, checklist and certificate-scan API contracts,
presentation-filename contracts, audit action codes, browser evidence, parity
register updates, QA disposition.

## Final Evidence

Approved authorities, package commands/results, digests, authz matrix, residual
risks (hosted scanning, EXP-08 list CSV, Badgy).
