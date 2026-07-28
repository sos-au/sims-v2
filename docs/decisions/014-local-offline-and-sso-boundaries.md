# Decision 014: Local Offline and SSO Boundaries

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Security, Platform, QA
Accepted: 2026-07-28 local-auth foundation approval.

## Decision Requested

Define what works without network access or Docker on a laptop, and answer whether
SSO remains part of the product plan.

## Proposed Direction

- Local deployment uses local authentication, local storage and local database;
  cloud identity and cloud object storage are not prerequisites.
- Docker Compose remains the development reference. A packaged local operator
  bundle may provide a supported non-Docker laptop path.
- First offline milestone is read-only operation with clearly labelled stale
  data. Offline writes require a separate queue, idempotency, conflict, replay,
  revocation and recovery contract.
- SSO remains planned as provider-neutral OIDC/SAML adapters for hosted profiles;
  it is not an active authority for local deployments and does not assign RBAC.
- Local MFA can use TOTP first; WebAuthn support needs platform evidence.

## Open Decisions

- Supported laptop operating systems and whether Docker may be a prerequisite.
- Whether any offline writes are required for first release.
- Hosted SSO providers, claims, provisioning/deprovisioning and group mapping.
- Local recovery/reset ownership and support process.

## Acceptance Evidence

- Local login, MFA, storage, backup and restore work without external identity or
  object storage.
- Packaged non-Docker bundle has install, upgrade, backup and recovery evidence if
  selected.
- No offline write claim appears until replay/conflict/revocation tests pass.
- Hosted OIDC/SAML adapters leave domain RBAC and centre policy unchanged.
