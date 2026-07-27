# Cross-Cutting Acceptance Matrix

Every parity or enhancement spec must address applicable rows.

| Gate | Required evidence |
|---|---|
| Identity | Local login/session, expiry, revocation, reset, abuse and privileged assurance. |
| Authorisation | National, centre-scoped, unscoped, expired and cross-centre allow/deny tests. |
| Data integrity | Foreign keys, unique rules, state transitions, transaction boundaries and concurrency. |
| API boundary | Typed request models, unknown-field policy, stable errors and OpenAPI update. |
| Frontend | Loading, empty, error, denied, mobile, keyboard and retry states. |
| Files | Type/size/content validation, access, storage lifecycle, cleanup and audit. |
| Migration | Fresh upgrade, representative data rehearsal, row counts, checksums, reconciliation and rollback decision. |
| Reports | Policy-filtered source, bounded output, export format, formula safety and access evidence. |
| Time | UTC instants, centre-local dates, DST and date-only handling. |
| Operations | Logs/metrics, timeout, retry, terminal failure, support receipt and runbook. |
| Recovery | Backup/restore, partial failure, idempotency and rollback behaviour. |
| QA | Independent review, finding disposition and affected-check rerun. |
