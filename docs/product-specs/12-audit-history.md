# Audit, Access History and Data Governance

Status: Approved
Primary scope label: security/reliability
Target phase: Foundation before sensitive production use
Approval evidence: User approved Spec 12 to proceed on 2026-07-31.

## Implementation Status

- Implemented today: generic `AuditLog` table, field-diff helper, audit route and
  selected calls from users, sevadars, waitlist and rotation flows.
- Implemented slice: typed event contract, bounded redaction, event metadata
  fields, Package 0 action/coverage registry, catalog-backed
  `record_registered` writer with fail-closed/rollback tests, and Package 2
  legacy action convergence (`0058_audit_history_convergence`) with
  `legacy_unknown` reconcile for unmapped rows.
- Specified but not implemented: complete mutation/read coverage beyond the
  registry inventory, member/attendance/document writers, protected-read
  evidence, retention, correction/reversal and database append-only enforcement.
- Known gap: deferred domains remain unwired; unmapped historical rows stay
  `legacy_unknown` until domain writers exist.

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
- [ ] Member, attendance, document upload/delete and protected-file reads produce
  the required audit/access evidence.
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
