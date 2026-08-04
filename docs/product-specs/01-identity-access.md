# Identity, Local Login and Access Control

Status: Active
Owner: Lead developer
Approvers: Product, Security, Privacy, Architecture, QA
Last reviewed: 2026-07-27
Approval evidence: Product owner approval for local-auth foundation, 2026-07-28.
Primary scope label: security
Domain labels: identity, authentication, authorisation, sessions, MFA
Target phase: Foundation
Authority: `decisions/001-local-provider-neutral-identity.md`,
`decisions/014-local-offline-and-sso-boundaries.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/018-audit-writer-and-database-enforcement.md`

## Implementation Status

- Built in local-auth foundation: provider-neutral identity/session tables, username/password login, HttpOnly server-side sessions, CSRF tokens for unsafe cookie requests, rate-limited generic login responses, logout/logout-all/password-change, DB-backed `/users/me`, admin-mediated local user provisioning, migrated-user password provisioning CLI, pending-principal zero-permission behaviour and provider-free frontend build.
- Verified locally: real-cookie backend tests no longer rely on global current-user overrides; frontend no longer mounts provider auth; external auth SDK and JWT verification dependency removed.
- Remaining before production-grade close: DB/cache-backed abuse throttling,
  TOTP/MFA, privileged-role reauthorisation, trusted-origin enforcement, full
  security-event audit coverage and browser QA evidence. Plan 16 owns these.
  Self-service reset-confirm and invitation acceptance are not release-contract
  flows for the admin-mediated local release.

## Outcome

Known users sign in locally via secure server-side sessions and get only centre-
scoped access stored in SIMS. Account creation and password recovery are admin-
mediated for the local release. Future MFA/SSO adds without touching domain/RBAC
code.

## Authority

- Decisions 001, 014, 017, 018 all Review. None authorise implementation.
- Threat model: `threat-models/identity-access.md`.
- Approval needs local/hosted profile, provisioning, MFA, break-glass decisions + real-auth red evidence.

## Scope

- Internal principal, identity-account, local-credential, session models.
- Local password login/logout/logout-all/password change.
- Operator provisioning and admin-mediated password recovery. No unapproved public
  registration, self-service reset or invitation flow.
- CSRF, rate limiting, timing-equivalent responses, security events.
- TOTP first MFA option. WebAuthn/OIDC/SAML adapter contracts only until separately approved.
- Existing role/permission/centre assignments kept.
- Site-scoped placement is authorisation boundary. Organisation context alone not enough for domain access.
- External IDs are migration/integration aliases only. Never authentication or authorisation credentials.
- Hosted identity may authorise user across many centres. Local deployment single-centre unless its profile declares another mode.
- SSO stays future OIDC/SAML adapter scope, not active login authority in local-only release.
- Hosted multi-centre profile later supports composed national-read and centre-write
  grants. This is not a local Phase 0 release blocker while that profile rejects
  multi-site/national grants.

## Contracts

- Identity account never grants role or centre access alone.
- Provider subject unique by provider and issuer. No email-only auto-linking.
- `user.id` is the immutable principal key. `username` is a login alias: unique
  within its approved namespace, mutable through audited admin action and never
  used as a foreign key in domain records.
- Password hash never returned, logged or put in client cookie.
- Cookie holds only opaque session identifier. Session server-side.
- Unknown, disabled, invalid-password responses generic and bounded.
- Role and centre access resolved from database policy per request.
- Pending principal with no active role/placement has zero domain permissions.
- Delegated role/site grant cannot exceed actor's current delegable permissions or
  site scope. Rejection is atomic: no partial role, placement, target-access or
  success-audit mutation; separate denial evidence is required.
- Hosted single-resource/mutation access denies missing, malformed or ambiguous site
  scope. Collection reads use requested-scope intersection with authorised scope and
  return an empty collection for a disjoint intersection without leaking existence.
- Password change, admin reset, disable, role revoke and membership changes
  reauthorise existing sessions.
- Admin-mediated recovery requires at least two reset-capable administrators per
  centre or an approved break-glass process before production use.
- Privileged role matrix requires TOTP before role activation and each sensitive
  action. Minimum coverage: system/user/security administrators, cross-centre/
  national operators, protected-data exporters, backup/restore operators.
- Exception records principal, exact role/actions/runtime profile, reason,
  compensating controls, independent Security approver, start and <=30-day expiry.
  No self-approval or silent renewal. Expiry/revocation reauthorises sessions and
  blocks privileged action. Break-glass is one-time, audited, post-use reviewed.

## API and UX

- `GET /auth/csrf`
- `POST /auth/login`
- `POST /auth/logout`
- `POST /auth/logout-all`
- `POST /auth/password/change`
- `POST /users` (privileged; admin provisioning)
- `POST /users/{id}/password` (privileged; admin-mediated password reset)
- `GET /users/me`

Self-service `password/reset-*` and `invitations/accept` are not release-contract
endpoints for the local profile (removed in Plan 16 Package 3). Host/console
break-glass may use `scripts/set_local_password.py` with session revocation.

Frontend must show loading, generic failure, expired-session, pending-role and MFA
challenge states. Recovery UX is admin-mediated unless Product later approves
self-service reset or invitations. No screen reveals whether account exists.

## Adapter Contract

`AuthenticationAdapter` returns typed principal, method, assurance level, expiry, verified claims. Local password, TOTP, WebAuthn, future OIDC/SAML implement the interface. Adapters cannot mutate SIMS domain data or assign RBAC.

## Acceptance

- [x] Local login works via real cookie and protected API route in backend integration tests.
- [x] Development bypass gone from runtime.
- [x] Password policy, hash configuration and dummy-verifier tests pass.
- [ ] Login and admin-recovery rate-limit matrix passes.
- [ ] CSRF and Origin tests pass for every cookie-authenticated mutation.
- [x] Session expiry, revoke-current and revoke-all pass in backend tests.
- [ ] Cross-centre role matrix passes for every protected route.
- [ ] Delegation tests prove grant ceilings for national/centre actors and atomic
  rejection with no partial target/success-audit mutation plus required denial event.
- [x] Authenticated pending user has zero effective domain permissions.
- [x] Provider-free build and repository search pass for runtime code.
- [x] TOTP tests cover enrolment, challenge, replay, recovery, factor change,
  privileged role/action enforcement, session reauthorisation.
- [ ] Exception tests cover exact scope, independent approval, <=30-day expiry,
  revocation, no silent renewal/self-approval, one-time break-glass review.
- [ ] OIDC/SAML adapter contract documented without making SSO prerequisite for local deployment.

## Deferred Hosted Activation Acceptance

These checks do not block local Phase 0. They become mandatory before hosted multi-
centre profile activation:

- [ ] Hosted multi-centre access and local single-centre isolation use separate
  runtime profiles.
- [ ] National read composes with centre-only write without widening write scope.
- [ ] Missing/malformed/ambiguous site scope denies protected single-resource and
  mutation requests. Disjoint collection scope returns empty without data leakage.

## Migration Plan

Reconcile existing users by reviewed canonical identity mapping, report email collisions, migrate role assignments unchanged, provision local credentials via approved path, then drop obsolete identity fields and dependencies.

## Test First

- Remove global auth override from integration path. Capture failing real-cookie protected-route test before implementation.
- Add red tests for disabled user, expired/revoked session, CSRF/origin, rate-limit,
  session precedence, cross-centre denial, delegation ceilings, atomic grant failure,
  denial audit, pending access and provider-free startup.
- Before hosted activation, add separate red tests for mixed hosted grants, malformed/
  missing scope and collection intersection.
- Keep dependency overrides only in labelled authorisation unit tests.

## Implementation Plan

1. Approve Decisions 001/014/017/018 and identity threat model.
2. `apps/backend/app/models`, `app/alembic`, `app/tests`: principal/account/
   credential/session migration and reconciliation tests.
3. `apps/backend/app/services`, `app/api`, `app/core`: local adapter/session,
   Pydantic auth routes, CSRF/rate-limit/audit boundaries.
4. `apps/frontend/src`: local-session guard and login/recovery states.
5. Remove provider coupling; run contract, browser and centre-scope gates.

## Verification

- `apps/backend`: `uv run --locked pytest app/tests/test_auth_service.py
  app/tests/test_local_auth.py app/tests/test_route_authz.py -q`; real-cookie tests
  must not use current-user dependency override.
- `apps/backend`: `uv run --locked alembic upgrade head`, full
  `uv run --locked pytest`, `uv run --locked ruff check .`,
  `uv run --locked mypy app`; zero failures/warnings/unexpected skips.
- `apps/frontend`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`; local-auth route guard tested.
- Monorepo root: provider-coupling search over apps, scripts, CI and docs; only
  approved migration/archive evidence may remain.
- Runtime: local profile with bypass disabled. Hosted adapter contract separately.
- Independent QA: login, expiry, revoke-all, pending role, denied cross-centre.

## Recovery

Migrations preserve existing user/role/site mappings and produce collision reports. Keep prior auth path disabled behind explicit rollback gate. Never enable two silent authorities or restore runtime superuser bypass.

## Final Evidence

Decision approvals, collision/reconciliation report, exact commands/results, browser evidence, provider-free search, QA disposition, residual risks, skipped checks.
