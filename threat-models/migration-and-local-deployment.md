# Migration and Local Deployment Threat Model

Status: Draft

## Threats

- Wrong source-to-target identity mapping.
- Duplicate or orphaned records.
- Partial import accepted as complete.
- Unauthorised access to local database/files/backups.
- Development credentials or customer data entering images/logs/Git.
- Migration role used by runtime requests.
- Upgrade failure leaving schema/data mismatch.
- Local installation continuing after account revocation without policy.

## Required Controls

- Immutable staged source and manifest checksums.
- Duplicate/ambiguity review queue and signed reconciliation.
- Bounded idempotent batches and durable progress.
- Separate migration/runtime credentials.
- Encrypted/protected local storage and backup guidance.
- Fresh upgrade/restore/rollback rehearsal.
- Explicit local identity and revocation policy.
- No production cut-over without variance report and owner sign-off.
