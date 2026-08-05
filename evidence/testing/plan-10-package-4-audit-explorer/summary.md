# Plan 10 Package 4 — Audit Explorer and Export

Branch: `feature/plan10-package-4-audit-explorer`
Recorded: 2026-08-05
Disposition: Package 4 PASS; Plan 10 remains Active (Package 5 open).

## Scope

- Bounded explorer filters: event_class, action, source, correlation_id + pagination UI.
- Selective ACCESS_ACTIVITY for investigative list queries (`entity_id` / `correlation_id`).
- Redacted CSV/JSON export with SHA-256 checksum + manifest headers.
- Registry actions: `audit.log.list`, `audit.log.export`, `audit.log.export.denied`.

## Deferred

- Document/file protected-read middleware
- Package 5 retention / outbox / external journal

Target SHA: `77c6730020ef68f43d29e816ebd78891fdbe4421`
