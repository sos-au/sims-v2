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

## Implemented controls

- The migration CLI requires explicit source database, source media, run and
  destination paths. It creates immutable source snapshots, disposable fresh
  targets, comparison digests and sealed run evidence. `publish-check` writes a
  receipt and does not promote a target.
- `simsctl deploy` accepts only a regular, non-symlink database at
  `0127_restricted_auth_sessions`, outside managed data and backup trees. It
  checkpoints, stages, validates and journals promotion, with rollback on
  failure. Deployment does not invoke migration.
- Compose keeps frontend and backend ports private, Caddy is the only web
  ingress, and the firewall limits web, SSH and mDNS input to configured IPv4
  ranges. Listener checks reject unexpected IPv6 web endpoints.
- Caddy's legacy bridge is redirect-only, discards access logs and does not
  authorise or serve profile content. `simsctl logs` bounds and redacts output.
- Server backup checkpoints the current schema, encrypts database/media/evidence
  and application-secret state, verifies the manifest and archive, and restores
  atomically with health-check rollback. The passphrase is a separate
  `0600` service-owned file.

## Evidence boundary

These controls are implemented in source and focused tests, but this repository
does not contain runtime evidence for a Debian/Proxmox host, PfSense, independent
LAN clients, certificate renewal, off-VM transfer, or restore rehearsal. Do not
mark the required controls effective for production until those scenarios have
runtime records. macOS host-only checks are not substitutes.
