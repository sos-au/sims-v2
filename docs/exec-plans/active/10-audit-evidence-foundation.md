# Audit Evidence Foundation

Status: Active
Owner: Lead developer
Authority: `product-specs/12-audit-history.md`,
`decisions/018-audit-writer-and-database-enforcement.md`
Approval evidence: User approved Plan 10 to proceed on 2026-07-31.
Feature branch: feature/plan10-domain-audit-capture

Dependency: eat Plan 01 Package 1 principal keys + Plan 12 Package 1 site-placement keys. No depend Plan 01 runtime auth Package 2; Plan 01 eat canonical writer before runtime mutations on.

Current slice: Core domain audit capture — wire Plan 10 `record_registered` /
`record_field_changes` at material sangat, sevadar, attendance, waitlist,
rotation, seva assignment, centre and seva-area mutation sites. Package 5
(retention, outbox, external journal) remains later. Certificate and sevadar
document-type catalog writes are included in this slice. Protected-read
middleware and seed-only reference tables remain deferred.

## Progress

- [x] Package 0: event classes, stable action codes, coverage registry, bounds
- [x] Package 1: canonical `record_registered` writer, same-transaction fail-closed tests, typed metadata at existing call sites
- [x] Package 2: existing history convergence (users/sevadar/waitlist/rotation/tour/mfa/QR legacy actions; members/attendance writers now live)
- [x] Package 3: database append-only enforcement (SQLite/MySQL triggers; maintenance mutation window; grants deferred)
- [x] Package 4: read evidence and history UX / export (explorer + selective access + redacted export)
- [x] Domain capture: sangat / sevadar / attendance / waitlist / rotation / seva / centre / seva_area writers
- [ ] Package 5: retention, outbox and external journal

2026-08-20 review state: Package 4 implementation is under hardening review after
Plan 10 merged to `main`. Package 5 and hosted MySQL app-role grants remain
explicit open boundaries.

2026-08-05 hardening scope: audit query parameters now use bounded Pydantic models;
list/export denials are recorded; pagination has a capped offset and stable ID
tie-breaker; CSV cells are formula-neutralised; export manifests report matched and
truncated results; user creation, rotation deletion/bulk status and sevadar resource
replacement now emit evidence; audit filter indexes are added in migration `0067`.
Denial evidence coalescing is atomically gated by migration `0068`; trusted
provisioning uses explicit system audit actions and national-scope authorisation.

## Package 0: Contract and Coverage Registry

- [x] Define event classes: domain change, config, security decision, access activity, system/import activity.
- [x] Define stable action codes, source channels, actor rules, scope, retention, redaction policy.
- [x] Map every material route/service mutation + protected read class to event contract before implementation-ready.
- [x] Bound event payload, field count, query/export size, retention work.

## Package 1: Canonical Writer

- [x] Swap limited field-string helper for typed canonical event writer.
- [x] Commit required domain mutation + audit event one transaction.
- [x] Record site/org scope, trusted actor, source, reason, correlation, subject version.
- [x] Redact secrets, tokens, raw documents, sensitive values before persist.
- [x] Make omission, writer failure, rollback observable + tested.

## Package 2: Existing History Convergence

- [x] Map current `AuditLog` rows + domain histories. No invent actor/source facts.
- [x] Cover remappable users, sevadar, waitlist, rotation, tour, MFA, QR legacy actions — bit by bit.
- [x] Use explicit `legacy_unknown` where evidence incomplete (e.g. historical sangat/update).
- [x] Reconcile row counts, linked subjects, timestamps before retire or supersede old history.
- [x] Live writers for sangat, sevadar lifecycle, attendance, waitlist, rotation and reference create/update.
- [ ] Documents/cards beyond QR remain deferred (no invented writers). Soft-delete/merge member APIs remain absent.

## Package 3: Database Enforcement

- [x] Restrict ordinary mutation of audit rows via BEFORE UPDATE/DELETE abort triggers (SQLite + MySQL).
- [x] Drop incompatible ``audit_log`` updated_at rewrite triggers; INSERT remains open for the writer.
- [x] Maintenance mutation window for approved Alembic/legacy scripts; converge fails closed under triggers.
- [x] Test direct SQL, ORM, bulk UPDATE/DELETE, trigger-disabled restore, and INSERT paths on disposable SQLite.
- [ ] MySQL app-role GRANT (SELECT/INSERT only on ``audit_log``) when hosted maintenance principal exists.

## Package 4: Read Evidence and History UX

- [x] Permission/site-scoped bounded audit explorer (class/source/action/correlation filters + pagination UI).
- [x] Selective access evidence for investigative list queries and all exports (`audit.log.list` / `audit.log.export`).
- [x] Redacted CSV/JSON evidence export with manifest + SHA-256 checksum headers.
- [x] Protected file reads record allowed and denied access evidence through
  `GET /files/{id}`; broader generated-output read evidence remains open.

## Domain Capture (this slice)

- [x] Sangat create/update/family/photo + waitlist ensure/remove side effects.
- [x] Sevadar create/register + scalar update + sub-resource replace summary.
- [x] Sevadar attendance record/checkout; sangat attendance create/update.
- [x] Waitlist create/update/contact; rotation cycle/proposal/feedback lifecycle.
- [x] Seva assignment create/update; centre create; seva_area create/update.
- [x] Seva demand remains covered (create/update/soft_delete).
- [ ] Suburbs/postcodes/languages/countries/events — no write APIs (seed/migrate only).
- [x] Document/certificate type catalog create/update writes — safe, centre-scoped
      evidence; broader generated-output reads remain a separate Plan 08 gap.

## Package 5: Retention and Integrity

- Add versioned retention classes, legal-hold hooks, bounded disposition.
- Add correction/reversal links. No edit original evidence.
- After key custody/storage approval: signed hash-chained journal outside replaceable app DB, separate write identity/access boundary (remote append-only service or separately protected local medium). Durable DB outbox relays idempotently; journal records sequence, event hash, prior checkpoint.
- Restore/startup compares DB outbox + external journal sequence/hash both ways; behind/ahead/divergent/unverifiable state fails closed for material writes until approved reconciliation. Direct SQLite replacement no replace journal proof.

## Exit Criteria

Canonical writer, durable outbox, signed external journal pass mutation rollback, relay crash/replay, key rotation/revocation, direct SQLite replacement, restore divergence, retention/hold, bounded explorer/export tests. No tamper-evidence claim, no production handoff while external journal/key boundary design-only.

Every material mutation has one canonical, redacted, site-scoped evidence path; current history reconciled; protected access evidence policy-driven; database enforcement stops ordinary audit mutation without making triggers business-context authority.
