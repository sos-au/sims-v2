# Local Deployment and Offline Readiness

Status: Approved
Owner: Lead developer
Approvers: Product, Platform, Security, QA
Last reviewed: 2026-07-28
Approval evidence: User approved Spec 13 on 2026-08-01 with Decision 002; current defaults remain in force pending implementation evidence.
Primary scope label: reliability/security
Target phase: Platform foundation; offline writes deferred
Authority: `decisions/002-database-and-local-deployment.md`,
`decisions/014-local-offline-and-sso-boundaries.md`,
`decisions/015-lan-https-and-card-url-compatibility.md`,
`decisions/023-stable-dependency-baseline-and-upgrade-governance.md`

## Outcome

An approved centre can run SIMS locally through Docker, a LAN/server profile or a
Windows/macOS package with explicit data, storage, authentication, backup and support
behaviour. No offline write capability is claimed until its full consistency contract
exists.

## Implementation Status

- Implemented today: Debian Docker/Compose deployment artefacts for Caddy,
  frontend, backend and Avahi mDNS; the guarded `deploy/simsctl` operator
  boundary; IPv4 LAN checks and firewall installation; split staging/production
  ACME storage selection; legacy HTTP redirect handling; and encrypted
  current-schema backup, verification, restore and operation journalling.
- Implemented today: deployment accepts only an existing database at
  `0127_restricted_auth_sessions`; migration is a separate manual per-centre
  workflow and is not coupled to Compose startup or deployment.
- Specified but not implemented: packaged non-Docker operator bundle, offline
  read-only mode, offline writes, cloud transfer, and a repository-provided
  image export/import workflow.
- Runtime validation unavailable: no Debian/Proxmox deployment, independent LAN
  client matrix, PfSense test, certificate renewal rehearsal, off-VM transfer or
  restore rehearsal is recorded by this documentation change. macOS host-only
  checks must not be used as acceptance evidence.
- Known gap: the initial image build uses connected Dockerfile pulls and package
  installs; fully disconnected image distribution is outside the implemented
  command set.

## Scope

- Compose profile for frontend, backend, database and storage.
- SQLite single-writer profile and hosted database profile.
- Local authentication and optional local MFA.
- Backup/export and restore remain privileged exceptions: approved backup operator
  must complete TOTP step-up even when MFA is optional for ordinary local users.
- Packaged non-Docker local operator bundle as an alternative distribution path,
  if Docker cannot be assumed on supported laptops.
- Stable data directory for packaged installs so SQLite database and media folder
  survive app-package replacement.
- External-service absence/failure behaviour.
- Backup/export, restore and upgrade runbook.
- Laptop-centre manual transfer of consistent SQLite backup file inside an encrypted
  transfer folder to national team, with manifest, integrity check, receipt and
  documented cadence.
- Server-centre inclusion in separate daily server backups, with proved SQLite/WAL
  consistency and restore rehearsal.
- LAN HTTPS reverse proxy, certificate renewal and stable deployment hostname.
- Legacy HTTP card/QR URL redirect compatibility.
- Offline read/write decision and future sync contract.
- Multi-device LAN profile where one nominated always-on SIMS machine owns the
  SQLite database and media folder, while other devices write through the backend
  over trusted LAN HTTPS.

## Invariants

- Local data remains authoritative for that installation under its declared mode.
- Authentication does not silently fall back to a development superuser.
- Local storage paths and permissions are explicit and backed up.
- HTTPS certificate trust and renewal behaviour are explicit for the supported
  device profile.
- Schema migrations are tested on the actual local database.
- Never copy a live SQLite main file as backup. Use SQLite backup/snapshot mechanism
  or quiesced DB+WAL capture, then verify restore before treating copy as recoverable.
- No unencrypted database backup rests on laptop storage. Stream snapshot into
  encrypted destination, or use encrypted temporary storage whose key is destroyed
  and artefact removed after verified packaging.
- Backup/export and restore authorisation, success, denial and failure are audited
  without database content, plaintext paths, credentials or encryption keys.
- Laptop transfer manifest records centre, backup time, schema/app version, file size
  and cryptographic digest. Approved transfer channel, encryption method, key
  custodian, cadence/RPO, retention and national restore owner stay explicit.
- National team verifies encrypted transfer receipt, digest and periodic restore.
  Failed/missing transfer remains visible; older copy is not called current.
- Daily server backup counts only if it captures transactionally consistent SQLite
  state and passes scheduled restore evidence.
- Cloud backup/synchronisation remains deferred; local release does not depend on a
  hosted service.
- Local SSO remains deferred for initial release; local login must meet the approved
  security standard without external identity.
- SQLite database files are never shared as writable network-drive state between
  app instances.
- Offline writes require idempotency key, base version, visible receipt,
  conflict handling and reauthorisation on replay.
- Revoked users and removed centre access cannot replay queued mutations.

## Acceptance

- [ ] One documented command starts the complete local stack.
- [ ] Fresh install, upgrade, backup, restore and failure recovery are rehearsed.
- [ ] Laptop profile produces consistent SQLite backup, packages it in encrypted
  transfer folder, transfers manually, records receipt/digest and restores at
  national team under approved cadence, key custody and retention.
- [ ] Backup test proves no recoverable plaintext snapshot remains after success,
  failure or interrupted packaging.
- [ ] Ordinary operator and unchallenged privileged operator cannot back up/restore;
  approved backup operator with TOTP step-up can, with bounded audit evidence.
- [ ] Server profile's separate daily backup proves DB/WAL consistency and restores
  on supported server target; file presence alone is not success.
- [ ] Local login works without external identity access.
- [ ] Supported laptop deployment has a documented Docker and non-Docker decision;
  neither path depends on cloud identity or cloud storage.
- [ ] Windows/macOS package upgrade preserves the existing SQLite database and media
  folder through a stable data directory or explicit stopped-app migration path.
- [ ] LAN multi-device profile proves every write goes through one backend connected
  to the source-of-truth SQLite database; no network-share SQLite write path exists.
- [ ] SQLite migration/runtime contract is proven if supported.
- [ ] Offline capability is labelled as read-only or read/write; write support
  requires queue, conflict, replay and revocation evidence.
- [ ] No offline write claim exists until conflict/replay tests pass.
- [ ] Data export is bounded, encrypted/protected and supportable.
- [ ] LAN deployment has trusted HTTPS without public application exposure, using
  a registered organisation domain, split DNS and automated DNS-01 renewal.
- [ ] Existing HTTP card URLs redirect to the HTTPS origin without reprinting.
- [ ] `.local` hostname limitations and certificate installation steps are clear
  to centre operators.

## Plan

1. Decide supported local laptop profile, operator ownership and Docker/non-Docker
   distribution.
2. Complete Compose parity and health checks.
3. Add local auth/MFA and reset/provisioning path without cloud dependencies.
4. Implement consistent SQLite snapshot + restore verification.
5. Define encrypted laptop transfer manifest/channel/key/cadence/retention/receipt and
   daily server backup consistency contract; rehearse national/server restore.
6. Define LAN HTTPS reverse proxy, hostname, certificate and renewal profile.
7. Test legacy HTTP card/QR redirects on supported browsers and scanners.
8. Prototype one read-only offline journey before any offline writes.
9. Specify sync only after domain conflict rules are accepted.
