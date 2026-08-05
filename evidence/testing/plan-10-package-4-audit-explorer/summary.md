# Plan 10 Package 4 — Audit Explorer and Export

Branch: `feature/plan10-package-4-audit-explorer`
Recorded: 2026-08-05
Disposition: Package 4 baseline PASS superseded by 2026-08-05 hardening review;
Plan 10 remains Active (Package 5 and hosted boundaries open).

## Scope

- Bounded explorer filters: event_class, action, source, correlation_id + pagination UI.
- Selective ACCESS_ACTIVITY for investigative list queries (`entity_id` / `correlation_id`).
- Redacted CSV/JSON export with SHA-256 checksum + manifest headers.
- Registry actions: list/export success and denial, bounded domain/export actions.
- Follow-up hardening: bounded Pydantic query models, denial evidence, formula
  neutralisation, stable paging, matched/truncated metadata, audit indexes and
  material writer coverage. Denial coalescing uses atomic migration `0065` gates.

## Deferred

- Document/file protected-read middleware
- Package 5 retention / outbox / external journal

Target SHA: `77c6730020ef68f43d29e816ebd78891fdbe4421` (baseline; follow-up hardening
is tracked on `fix/plan10-audit-hardening` before merge).
