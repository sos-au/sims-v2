# Decision 018: Audit Writer and Database Enforcement

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Security, Privacy, QA
Accepted: 2026-07-28 local-auth foundation approval.

## Decision Requested

Choose an audit-history implementation that records meaningful actor, scope,
source, reason and field evidence while remaining reliable across SQLite and
MySQL profiles.

## Recommendation

Use one canonical application/service audit writer inside the same transaction as
each material mutation. Use database constraints, grants and targeted triggers
as defence-in-depth for append-only protection and critical cross-table
invariants. Do not use generic per-table triggers as primary audit generation.

## Why Generic Triggers Are Insufficient

- A database trigger sees row changes, not trusted request actor, assurance,
  source channel, reason, import batch, correlation ID or approval context unless
  fragile connection/session variables are supplied.
- Triggers cannot capture protected reads, downloads, exports or failed policy
  decisions.
- ORM bulk updates, raw SQL, migrations and external workers can produce
  inconsistent trigger semantics unless every path is tested per dialect.
- Generic old/new strings lose semantic action, correction/reversal, redaction,
  version and source meaning.
- SQLite and MySQL trigger syntax/transaction behaviour differ, increasing
  migration and runtime drift.

## Canonical Audit Contract

Each required event records bounded typed data:

- event ID, event code and schema version;
- entity/subject type, UUID and version;
- organisation/site scope and trusted actor/principal;
- server record time plus optional business-effective time;
- source channel: web, scan, import, migration, worker or system;
- action outcome, reason and correlation/idempotency references;
- redacted typed field changes or safe digest/reference values;
- retention class, policy version and correction/reversal links.

Passwords, tokens, session IDs, keys, raw documents, full request bodies and
unbounded free text never enter audit evidence.

## Database Role

- Audit insert and owning mutation commit atomically.
- Ordinary runtime roles cannot update, delete or truncate audit events.
- Targeted triggers may reject mutation of audit rows or enforce a required linked
  history/projection invariant.
- DB owner/maintenance privileges remain separate from runtime permissions.
- Trigger state, grants and definitions require migration/catalogue tests for each
  supported dialect.

## Acceptance Evidence

- Omitted-writer, direct-SQL, bulk-update and trigger-disabled tests fail safely.
- Mutation rollback also rolls back its required audit event.
- Audit reads are permission/site scoped and redacted.
- Protected reads/downloads/exports use selective access evidence; routine views
  are not blanket logged.
- Batch output generation/download, explicit print results, retries, card
  replacement, manifest reconciliation and intake matching use correlation and
  idempotency references in their audit events.
- Retention, correction/reversal, restore and integrity verification are tested.
