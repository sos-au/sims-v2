# Protected Media, Documents and Reports

Status: Approved
Owner: Lead developer
Approvers: Product, Security, Privacy, Operations, QA
Date: 2026-07-27
Authority/spec: [Spec 05](../../product-specs/05-documents-certificates-id-cards.md),
[Spec 10](../../product-specs/10-reports-exports.md),
[Spec 18](../../product-specs/18-photo-capture.md),
[Decision 010](../../decisions/010-photo-capture-and-normalisation.md),
[Decision 011](../../decisions/011-media-storage-and-headshot-contract.md),
[Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md),
[Decision 021](../../decisions/021-id-card-batch-and-distribution-lifecycle.md)
Scope label: parity/security
Approval evidence: User approved Plan 08 on 2026-07-29; protected file access remains a Package 1 entry gate.
Feature branch: feature/plan08-headshot-contract
Retirement gate: Plan 08 cannot remove availability report/runtime paths until
Decision 028 is Accepted and AV-04-08 is `RETIREMENT_ACTIVE`
(`evidence/retirement/plan-24-availability-retirement-active.json`).

## Purpose

One protected-artefact pipeline: headshots, documents, ID-card batches, generated
PDF/report output. Deterministic provenance, centre scope and policy-bounded
retention.

## Progress

- [x] Decisions 010/011/013/021 accepted or ratified; specs 05/10/18 approved.
- [ ] Plans 01/15/10 handoffs + red baselines captured.
- [ ] Packages 1-3 done, migration/browser evidence.
- [ ] Independent QA, rerun, handoff done.

## Discoveries

- Document/file routes exist. Canonical 800x1000 headshot contract and normalised
  operator crop request now apply to new uploads; named derivatives are emitted.
  Bounded legacy backfill command is available; card batch and report workflows
  remain open. Named document versioning, centre requirement rules beyond
  `is_required`, and certificate protected uploads moved to Plan 09b (2026-08-06).
- Plan 15 owns identifier aliases/QR credentials. Plan 10 owns audit writer/journal.
- Decision 010 accepted with pinned 800x1000 v1 headshot dimensions.

## Security Findings

- [x] `P08-AUTH-001` closed 2026-07-29: `apps/backend/app/api/routes/files.py::serve_file`
  requires authenticated `member.read` access, resolves the owning member or
  sevadar centre, and rejects out-of-scope reads before opening storage. Owner:
  Package 1. Regression coverage: `app/tests/test_route_authz.py`.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Remove alerts, auth/SSO, LAN HTTPS, release work. | Other plans own those. | Plan 08 touch protected artefact pipeline only. |
| 2026-07-27 | Plan 08 owns card/media domain tables. | Kill migration overlap with Plans 15/12. | Other plans consume this handoff. |
| 2026-07-29 | Initial release uses local disk and a 4:5 headshot master. | Local laptop/server deployments do not need hosted storage or malware scanning before release. | Azure/S3, hosted scanning and retention automation remain later milestones; centre-specific card fields stay configurable. |
| 2026-08-05 | Name Package 2b formats Paper Print (PDF) and Badgy Print (XLSX); keep ownership in Plan 08. | Product supplied legacy PDF + Badgy sample; Plan 22 was then blocked on Decision 027. | PAR-015 proceeds as 2b after 2a; Spec 23 stays Draft. |
| 2026-08-06 | Hand Spec 05 named-document requirements, document-version lifecycle, certificate protected uploads and protected-read evidence to [Plan 09b](09b-named-documents-and-certificate-evidence.md). | Package 2 delivered ID-card register/print; `test_document_versions.py` and ENH-005 never shipped under Plan 08. | Plan 08 keeps headshots, ID-card batches/print and report provenance; Plan 09b owns PAR-006 / PAR-017 document remainder / ENH-005. |

## Non-goals

- Identifier alias/QR credentials (Plan 15), temporary-card credentials (Plan 07).
- Auth/MFA/SSO (Plan 01), audit writer/journal (Plan 10).
- Notifications/alerts (deferred spec 14), LAN/runtime packaging (Plans 09/14).
- Biometric recognition, public file URLs, provider-specific storage logic in routes.

## Context and Contracts

- Consume Plan 01 authenticated principal/site context, Plan 15 alias/QR resolver,
  Plan 10 append-only audit interface. Do not redefine their tables/services.
- Plan 08 owns `media_asset`, card-batch/item/output, generated-artefact
  models/migrations. Document-version / named-requirement / certificate-evidence
  schema is owned by [Plan 09b](09b-named-documents-and-certificate-evidence.md)
  after the Package 1 storage contract. Plan 12 adds cross-cutting integrity
  constraints only after domain schema handoff.
- Every route: Pydantic request/response models, centre policy, bounded sizes.
- Canonical master/derivatives, immutable generated output, checksums, timezone-aware
  UTC provenance and policy-bounded retention = server authority. Frontend state
  derived only.
- Initial release storage profile is local disk on laptops/local servers. Hosted
  object storage, malware scanning and automated media-retention cleanup require
  later milestone approval.

## Ordered Packages

### Package 1: Headshots and Storage

Prerequisite: Decisions 010/011, spec 18, Plan 01 context. Allowed current paths:
`apps/backend/app/models/file.py`, `app/services/files.py`, `app/api/routes/files.py`,
`scripts/import_sevadar_photos.py`, `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`;
new `app/models/media_asset.py`, `app/services/headshots.py`,
`src/components/sevadars/headshot-editor.tsx` + matching tests/migration. No-touch:
auth, identifier/QR, audit-writer code. First red:
  `uv run --env-file .env.test pytest app/tests/test_headshot_contract.py
  app/tests/test_route_authz.py -q` fails orientation/crop/EXIF/access/orphan
  cases. Handoff: migration revision,
  canonical 4:5 derivative hashes, mobile browser evidence, cleanup report.

### Package 2: Documents and ID-Card Batches

Prerequisite: Package 1 storage contract, Plan 15 alias/QR handoff.

**Ownership split (2026-08-06):** named document requirements, document
slot/version lifecycle, certificate protected uploads and document/certificate
protected-read audit evidence moved to
 [Plan 09b](09b-named-documents-and-certificate-evidence.md). Plan 08 Package 2
retains ID-card register and print adapters only. Existing sevadar document upload
foundation (centre types, `is_required`, basic ingest) remains the Package 1
 storage consumer Plan 09b extends — do not regress those routes under Plan 08.

Historical first-red referenced `test_document_versions.py`; that file was never
shipped here. Allowed current paths for remaining Package 2 work: new/updated
`app/models/id_card.py`, `app/services/id_cards.py`, `app/api/routes/id_cards.py`,
card UI/tests, forward migrations only. Never rewrite existing revisions.
No-touch: QR credential/token-history, audit journal tables, and Plan 09b
document/certificate schema once Active.

#### Package 2a (done): physical-card register only

Shipped: `id_card` / `id_card_event`, issue → distribution → ACTIVE handover,
expiry flag, revoke/void/replace, permissions `id_cards.read|write|revoke`,
register list/detail UI and sevadar ID & QR live status. Migration
`0066_id_card_register`. Tests: `app/tests/test_id_cards_register.py`.
Defers batch tables, print adapters, print-attempt and distribution manifest to
Package 2b (PAR-015). Plan 22 does **not** own this baseline.

#### Package 2b-paper (done / PAR-015)

Shipped: `id_card_batch` / `id_card_batch_item` (migration `0067`), approved
centre-scoped template records (migration `0087`), candidate filter (no live
card), template-backed Paper Print PDF renderer (photo 800×1000 `card_print`
derivative preference, 4:5 placement, opaque QR data),
`GET /id-cards/print-candidates`, `POST /id-cards/paper-print` (streamed PDF;
issues DRAFT cards + refreshes QR; does not mark `PRINTED`), UI `/id-cards/print`.
Changed by Decision 040 (Plan 32): print uses the existing card row and issues a QR
code only when the card has none, and the UI is the ID Cards screen.
`GET/POST /id-cards/templates` stores centre-scoped template versions and a
separate approval action activates them;
Paper and Badgy output requests can reuse one batch snapshot. Tests:
`app/tests/test_id_card_paper_print.py`.

#### Package 2b-badgy (done / PAR-015)

Prerequisite: 2b-paper. Shipped same eligibility filter and batch model,
`POST /id-cards/badgy-print`, approved sample columns, package-local photo ZIP,
checksum manifest, password protection and extraction instructions. Print-result
and distribution manifest remain follow-on. Authority stays Decision 021 / Spec 05.

Evidence inputs:
- XLSX sample: `20260414_cards-to-be-printed_07-reprint.xlsx` columns
  `Text1,Text2,Image1,Barcode1,Text3,Text5,Text4`.
- Product supplied query mappings are recorded in the implementation tests and
  centre-scoped template fields; no server media paths enter the workbook.

Non-goals: PVC attendance gate, request queue, temporary-card handoff,
duplex/A3 (Plan 22 after Decision 027 Accepted).

### Package 3: PDF Provenance and Reports

Prerequisite: Packages 1/2, accepted Decision 013. Spec 10 Plan step 1 catalogue
(2026-08-06) lists open RPT-/EXP- IDs on Django `origin/master` ↔ v2
`origin/main`; this package supplies shared provenance/CSV/PDF runtime those
gaps consume (especially RPT-07 server profile PDF and formula-safe exports).
Allowed:
`apps/frontend/src/app/(app)/reports/page.tsx`; new `app/services/reporting.py`,
`app/api/routes/reports.py`, renderer/font assets, tests. No alerts/delivery jobs.
First red: `uv run --env-file .env.test pytest app/tests/test_report_provenance.py -q`
fails UTC/DST, scope, Unicode, reproducibility, formula-injection, policy and
cleanup cases. Handoff: renderer/font versions, data/template hashes, output
checksums, retention/expiry/legal-hold policy, supersession lineage, cleanup
evidence and browser/export evidence.

## Concrete Steps

1. Approve authorities; create feature branch; capture each first-red command.
2. Set plan `Active`; one package/PR at a time, declared paths only.
3. Run package migration, API/client, browser gates before next package.
4. Give Plan 12 exact domain-table/revision handoff for integrity sweep.
5. Independent QA on immutable target SHA + artefact digests; fix, rerun full suite.

## Validation

- Test DB guard: `uv run --env-file .env.test python -m app.cli verify-test-database`;
  expect disposable SQLite path, never development `db.sqlite3`.
- Backend: `uv run --env-file .env.test alembic upgrade head`, package tests above,
  `uv run --env-file .env.test pytest`, `uv run ruff check .`, `uv run mypy app`;
  zero failures/warnings/unexpected skips.
- Frontend: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`;
  generated API types clean.
- Runtime: root `docker compose config`, `docker compose build`; mobile 4:5
  headshot, protected document, 500-card batch, PDF/report flows, two-centre
  fixtures. Local disk is required for initial release; hosted adapters are
  milestone-specific.
- Independent QA binds target SHA, migration head, generated artefact digests.

## Recovery

Stop at package boundary. Before target migration: create/hash target backup; restore-
rehearse on disposable clone, record start/end revisions. On count/hash/FK
mismatch: freeze target writes, restore target backup, run previous revision smoke,
reconcile generated files by manifest. Never delete source media/card history or
overwrite generated output. Revoke exposed file links, quarantine orphaned files
under incident policy. Expired generated output cleanup requires policy and
legal-hold checks plus an auditable disposition.

## Artefacts and Interfaces

Migration/API/client diffs, media/card/report manifests, renderer/font matrix,
policy/retention matrix, checksums, browser/print evidence, cleanup/orphan report,
restore rehearsal, QA report.

## Final Evidence

Approved authorities, exact paths/commands/results, migrations and counts, artefact
digests, runtime/browser evidence, QA disposition, skipped checks, residual risk.
