# Audit, Access History and Data Governance

Status: Approved
Primary scope label: security/reliability
Target phase: Foundation before sensitive production use
Approval evidence: User approved Spec 12 to proceed on 2026-07-31.

## Implementation Status

- Implemented today: generic `AuditLog` table, field-diff helper, audit route and
  catalog-backed writers for users, MFA, QR, sangat, sevadar, attendance,
  waitlist, rotation, seva demand/assignment, centre and seva-area mutations,
  plus selected export access evidence.
- Implemented slice: Packages 0–4 — typed writer/registry, history convergence,
  append-only triggers, bounded explorer filters, selective audit list access
  evidence, protected file-read evidence, and redacted CSV/JSON export with
  manifest/checksum. Domain capture slice wires core people/attendance/ops/
  reference mutations to the same writer.
- Specified but not implemented: retention, correction/reversal, MySQL app-role
  GRANT split, and external journal.
- Known gap: card/wallet lifecycle beyond QR; seed-only reference tables
  (suburb/postcode/language/country/event) have no write APIs; unmapped
  historical rows stay `legacy_unknown`; Compose ``sims`` remains schema owner
  (trigger enforcement without GRANT split).
- Implemented extension: certificate-type and sevadar-document-type catalog
  create/update mutations emit safe, centre-scoped audit evidence.
- Specified but not implemented: document protected-read middleware, retention,
  correction/reversal, MySQL app-role GRANT split, and external journal.
- Known gap: broader generated-output reads and card/wallet lifecycle beyond QR;
  seed-only reference tables (suburb/postcode/language/country/event) have no
  write APIs; unmapped historical rows stay `legacy_unknown`; Compose ``sims``
  remains schema owner (trigger enforcement without GRANT split).

## Outcome

SIMS can answer who changed sensitive records, who accessed protected records,
what changed, when it changed and which authorised scope applied, without
creating a second uncontrolled source of truth.

## Scope

- Append-only change history with before/after diff or safe field summary.
- Sensitive-read/access evidence for profiles, files, exports, cards and reports.
- Profile-sheet/PDF generation evidence including template version, data
  snapshot/checksum and persistence/retention policy.
- Attendance provenance, manual override, retrospective entry and import-batch
  evidence.
- Intake matching decisions, temporary-subject promotion/linking, fuzzy-match
  algorithm version and reversals.
- Actor, principal, centre scope, request/correlation ID and trusted time.
- Redaction, retention, export and legal/support access rules.
- Domain history projections linked to canonical audit event IDs.
- Canonical application writer is the primary source; database triggers are
  targeted enforcement only, not a replacement for trusted actor/context capture.

## Invariants

- Audit records cannot be updated/deleted by ordinary runtime code.
- Passwords, tokens, raw documents and full sensitive payloads never enter logs.
- Unknown or cross-centre actors cannot create tenant-scoped audit records.
- Security-reducing actions fail safely if mandatory evidence cannot be written.
- Retention cleanup is bounded, idempotent and hold-aware.
- Audit queries are themselves permission-controlled and access-recorded.

## Acceptance

- [ ] Creates, updates, deletes, corrections, exports and sensitive reads produce expected evidence.
- [ ] Profile-sheet and ID-card generation records actor, template, timezone-aware
  UTC `generated_at`, immutable centre/timezone/locale context ID/version/hash, data
  snapshot/checksum, policy classification, retention class/policy version, retention
  policy and logical generation ID and SHA-256 output checksum, including streamed
  output; file ID, revision and
  timezone-aware UTC `retention_expires_at` are required when persisted and absent
  for streamed output; streamed output records timezone-aware UTC
  `stream_expires_at`.
- [x] Core `GET /files/{id}` document/certificate reads emit allow, deny and
  storage-failure evidence. Repeated identical reads are best-effort coalesced
  for 60 seconds.
- [ ] Profile-sheet, ID-card and other generated-output reads produce their
  required audit/access evidence.
- [ ] Attendance source, operator, reason, card/import reference and event-versus-
  entry time are auditable without exposing unnecessary personal data.
- [ ] Import-row decisions, candidate acceptance/rejection, temporary-card
  assignment and later identity linking are auditable without logging raw
  sensitive payloads.
- [ ] Direct ORM/raw SQL bypass tests fail or create evidence as designed.
- [ ] Before/after data is redacted according to field policy.
- [ ] Cross-centre audit queries are denied.
- [ ] Permitted audit queries and exports create access events with actor, scope,
  purpose/correlation and redacted result metadata; denied attempts are also
  recorded without leaking query contents.
- [ ] Batch render/download, explicit physical print results, retries, damaged or
  replaced cards and distribution-manifest imports produce lifecycle evidence.
- [ ] Retention, legal hold and bounded cleanup are tested.
- [ ] Generated-output supersession never overwrites prior evidence; expired blobs,
  purgeable artefact metadata and links are cleaned idempotently only after policy
  and hold checks, while required provenance and audit history remain.
- [ ] Operator support can investigate without seeing secrets or unnecessary PII.

## Plan

1. Define event taxonomy, redaction registry and retention policy.
2. Add canonical writer/service boundary.
3. Add database grants/constraints and targeted append-only/link-integrity guards.
4. Add domain history links and selective access-event middleware/service hooks.
5. Add audit query/export UI and policy tests.
6. Add cleanup, integrity and recovery evidence.
