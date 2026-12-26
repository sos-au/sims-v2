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
- `simsctl update` validates the current database, creates an encrypted backup,
  stops the backend writer, runs the Compose `migrate` service with
  `python -m alembic upgrade head`, then starts the full stack and waits for
  health-gated Caddy, mDNS, frontend and backend services. A migration failure
  leaves the backend stopped with the verified backup available.
- The rare host checks remain in `deploy/setup-host.sh`; the public `simsctl`
  command surface does not expose host bootstrap or database-selector commands.
- Compose keeps frontend and backend ports private, Caddy is the only web
  ingress, and the firewall limits web, SSH and mDNS input to configured IPv4
  ranges. Listener checks reject unexpected IPv6 web endpoints.
- Caddy's legacy bridge is redirect-only, discards access logs and does not
  authorise or serve profile content. `simsctl logs` bounds and redacts output.
- Server backup checkpoints the current database, records its actual Alembic
  revision, encrypts database/media/evidence, verifies the manifest and
  archive, and restores atomically with health-check rollback. The passphrase
  is a separate `0600` service-owned file. Backups do not contain
  `SIMS_SECRET_KEY`.

## Evidence boundary

Focused tests cover the source controls. An isolated Compose-first smoke test on
the Debian test VM also covered a disposable previous-head database, encrypted
backup verification, migration to the current Alembic head, health-gated
Compose services and a forced migration failure that left the backend stopped.
The test used separate data, high test ports, bridge-mode mDNS and cached images.
It does not provide evidence for production host-network mDNS, ports 80/443,
certificate renewal, firewall rules, independent LAN clients, off-VM transfer or
restore rehearsal. Do not mark the required controls effective for production
until those scenarios have runtime records. macOS host-only checks are not
substitutes.
