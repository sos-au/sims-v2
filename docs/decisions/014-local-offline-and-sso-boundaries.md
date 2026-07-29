# Decision 014: Local Offline and SSO Boundaries

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Security, Platform, QA
Accepted: 2026-07-28 local-auth foundation approval.

## Decision Requested

Define what works without network access, Docker or hosted identity on a laptop, and
answer whether SSO blocks initial release.

## Proposed Direction

- Local deployment uses local authentication, local storage and local database;
  cloud identity and cloud object storage are not prerequisites.
- Initial release relies on approved local login, not SSO. This standardises release
  across centres running a single laptop package and larger parent centres running
  a LAN or server profile that also maintains registered satellite centres.
- Windows and macOS packages are the intended end-user local path once Decision 008
  and Plan 14 approve the target matrix. Docker Compose remains the development
  reference and an optional server/operator profile, not a desktop prerequisite.
- Packages keep the SQLite database and media folder in a stable data directory
  outside the replaceable app package, with documented backup, upgrade, migration,
  verification and rollback steps for every release.
- Offline writes are deferred from the initial release. First disconnected milestone
  is read-only operation with clearly labelled stale data. Offline writes require a
  separate queue, idempotency, conflict, replay, revocation and recovery contract.
- SSO remains planned as provider-neutral OIDC/SAML adapters for hosted profiles;
  it is not an initial-release blocker, not an active authority for local deployments
  and does not assign RBAC.
- Local MFA can use TOTP first; WebAuthn support needs platform evidence.

## Offline Write Options

- Recommended initial-release profile for multiple devices at one property: one
  nominated always-on SIMS machine owns the SQLite database and media folder; other
  devices use the backend over trusted LAN HTTPS. Writes pass through one running
  backend process, so no SQLite file sharing or merge logic is needed.
- Disconnected laptop profile: read-only snapshot only until sync is separately
  approved. UI must label stale data and disable writes that cannot reach the
  source-of-truth backend.
- Deferred sync profile: each offline device has its own local queue/database plus
  idempotency keys, base versions, conflict UI, replay ordering, revoked-user checks
  and recovery evidence before any write claim.
- Forbidden profile: multiple app instances writing the same SQLite file through a
  network share or copying a live database file as sync. That risks corruption and
  lost writes.

## Open Decisions

- Supported Windows/macOS versions, architectures and package owner.
- Exact stable data-directory location and migration/rollback runbook for packaged
  releases.
- Future offline-write profile, if Product later promotes it: LAN-only writes,
  read-only snapshots, queued sync or hosted service.
- Hosted SSO providers, claims, provisioning/deprovisioning and group mapping;
  deferred until hosted activation.
- Formal support ownership for local recovery/reset beyond the initial local-admin
  reset, backup and restore minimum.

## Acceptance Evidence

- Local login, MFA, storage, backup and restore work without external identity or
  object storage.
- Packaged Windows/macOS bundle has install, upgrade, migration, backup, restore and
  rollback evidence when selected for release.
- Upgrade instructions prove safe handling of an existing SQLite database and media
  folder without copying a live database file.
- LAN profile proves all writes go through one nominated backend owning the SQLite
  database; no network-share database write path exists.
- No offline write claim appears until replay/conflict/revocation tests pass.
- Hosted OIDC/SAML adapters leave domain RBAC and centre policy unchanged and are
  not required for initial local release.
