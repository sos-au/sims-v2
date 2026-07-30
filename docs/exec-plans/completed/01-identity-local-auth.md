# Provider-Neutral Local Identity

Status: Completed (foundation slice)
Owner: Lead developer
Approvers: Product, Security, Privacy, Architecture, QA
Date: 2026-07-27
Scope label: security
Approval evidence: Product owner approval for local-auth foundation, 2026-07-28.
Feature branch: `feat/local-auth-foundation`
Authority: `product-specs/01-identity-access.md`,
`decisions/001-local-provider-neutral-identity.md`,
`decisions/014-local-offline-and-sso-boundaries.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/018-audit-writer-and-database-enforcement.md`
Threat model: `threat-models/identity-access.md`

## Purpose

Swap bypassed/provider-coupled auth for local server sessions + database authz.
Keep future adapter boundaries. Production-grade privileged assurance is owned by
Plan 16.

## Progress

- [x] Current auth override/bypass gap recorded.
- [x] Governing decisions accepted for provider-neutral local-auth foundation.
- [x] Local session cookie implementation and provider-removal slice complete.
- [x] Real-cookie backend evidence captured.
- [x] Independent diff review complete; blockers fixed.
- [x] Local backend/frontend/docs/migration verification complete.
- [x] PR CI and merge handoff complete.

## Discoveries

- Tests overriding current-user dependency prove nothing about authentication.
- Local and hosted centre scope need separate runtime profiles.
- Provider removal needs user/role/site reconciliation evidence first.
- TOTP/MFA, durable abuse throttling and privileged reauthorisation remain
  production gates under Plan 16.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Real-cookie protected-route failure is Package 0 gate. | Unit authz overrides cannot prove login. | No schema/auth implementation before red evidence. |
| 2026-07-27 | Keep SSO adapters disabled pending separate approval. | Local LAN operation is canonical first release. | No external provider becomes silent authority. |

## Non-goals

- Public self-registration.
- Email-only account linking.
- Active OIDC/SAML/WebAuthn rollout without accepted scope.
- Role/site redesign outside reconciliation needed for identity migration.

## Context and Contracts

- Browser cookie holds opaque session ID only; server holds session authority.
- Identity claims never grant role/site access.
- Every request checks revocation + database policy; no runtime bypass.
- Pending principal resolves zero domain permissions. Role/site delegation cannot
  exceed actor's current delegable permission/site ceiling and rejects atomically.
- Hosted policy later composes national read with centre write per action/site,
  denies malformed/missing scope and intersects collection scope. Local Phase 0
  keeps hosted grants disabled; these cases do not block local-only release.
- API boundary uses Pydantic models; external calls stay in adapters.
- Source worktrees/target monorepo paths follow Decision 009 cutover state.

## Ordered Packages

1. Make authentication tests real; close development/frontend bypasses.
2. Close centre-isolation and protected-file access defects.
3. Harden login enumeration, abuse limits, password verification, session hygiene.
4. Add CSRF/origin controls as defence-in-depth for cookie mutations. `SameSite=Lax` already blocks ordinary cross-site POST cookies.

### Package 0: Approval and Red Baseline

Contract: docs/tests only; no runtime auth changes. Allowed decisions/spec/threat
model, auth tests and inventory. No-touch user data. Red: real-cookie protected
route fails without override. Handoff: approval links, provider inventory, red log.

- Approve identity posture, provisioning, password, session, CSRF, MFA, SSO boundaries.
- Add failing tests: session precedence, provider-free startup, real cookie auth.
- Drop global authentication dependency override from auth integration tests; keep only in isolated authorisation tests with explicit labels.
- Run auth integration tests with development bypasses disabled.
- Capture all provider-specific references and data fields.

### Package 1: Schema

Contract: depends Package 0 plus accepted Plans 00/11 quality/path handoffs. Allowed
`apps/backend/app/models`, `app/alembic`,
model tests and mapping/reconciliation scripts. No runtime authority switch.
Red: fresh/upgrade/collision/rollback tests. Handoff: migration + account map.

- Add principal/identity-account/local-credential/auth-session boundaries.
- Add security-version and assurance fields.
- Keep role and centre assignments.
- Generate collision and ambiguous-account report.
- Test fresh migration, representative upgrade, safe rollback.

### Package 2: Local Auth

Contract: depends Package 1 reconciliation, Plan 12 Package 1 site placement and
Plan 10 canonical writer handoffs. Allowed auth service/adapter,
dependencies, Pydantic routes/schemas, session store, security events and tests.
No provider removal yet. Red: login/session/CSRF/rate-limit/revocation tests.
Handoff: API contract and bypass-disabled runtime proof.

- Add foundation password policy and measured hash configuration. Follow-up
  review on 2026-07-30 tightened this to the documented NIST/OWASP baseline
  below; production-grade MFA, durable throttling and fuller blocklist controls
  remain Plan 16 gates.
- Add dummy verification and bounded login input.
- Canonicalise email at account creation and login; enforce case-insensitive uniqueness; report existing mixed-case collisions.
- Add CSRF, rate limits, generic responses, reset, provisioning.
- Add session rotation, idle/absolute expiry, revoke-current/all, cleanup.
- Add TOTP enrolment/challenge/recovery and enforce approved privileged-role matrix.
  Add scoped <=30-day exception, expiry/revocation reauthorisation and one-time
  break-glass audit tests; privileged production use stays blocked until these pass.
- Throttle `last_seen_at` writes; purge expired/revoked sessions safely.
- Fix development bypass precedence; drop runtime superuser fallback.
- Add protected file/session and security-event integration.
- Consume Plan 12 placement keys in effective-access and role-grant services. Add
  pending-principal, grant-ceiling, atomic rejection and denied-policy audit tests
  without adding custom-role or role-administration UI scope.
- Frontend local-auth production mode needs authenticated session guard. `LOCAL_AUTH=true` must not mean route protection pass-through.
- Drop or gate Clerk sign-in component when provider-free local auth selected.

### Package 3: Frontend and Removal

Contract: depends Package 2 runtime proof. Allowed frontend auth guard/states,
provider dependency/config removal, generated contracts and tests. No public
registration. Red: unauthenticated/expired/pending-role browser states. Handoff:
provider-free build/search and browser QA.

- Swap provider middleware for local session UX guard.
- Add login, logout, reset, expired-session, pending-role states.
- Clear query cache on identity/centre change.
- Drop provider dependency, bridge, env vars, webhook, stale docs.
- Drop Clerk-shaped local-user test values and schema coupling.
- Run repository-wide search and build/contract checks.

### Package 4: Optional Adapters

Contract: optional, separate accepted requirement. Disabled by default. Allowed
adapter modules/tests only; cannot assign RBAC/domain data. Red: assurance,
issuer/claim/replay/recovery tests. Handoff: approved adapter or explicit skipped
record with owner.

- Add WebAuthn only after browser/recovery scope approved.
- Add OIDC adapter for named SSO requirement with PKCE and strict claims.
- Add SAML only with explicit enterprise requirement and protocol tests.

## Deferred Hosted Activation Handoff

Not a Plan 01/local Phase 0 completion gate. Before hosted multi-centre activation,
run real-route tests for national-read/centre-write composition, malformed/missing
scope denial and empty collection intersection. Hosted implementation needs separate
approved activation scope; this plan only preserves compatible resolver boundaries.

## Concrete Steps

1. Approve decisions/spec/threat model; record provisioning/recovery owners.
2. Create feature branch; drop global auth override from integration path; capture
   red browser/API test, then set plan `Active`.
3. Add migration
   and collision reports before changing runtime authority.
4. Build local session path package-by-package with focused green tests.
5. Swap frontend provider guard; drop provider coupling only after parity proof.
6. Run migration, security, centre-scope, browser, independent QA gates.

Workdirs: current `sims-backend`/`sims-frontend` until cutover; target
`apps/backend`/`apps/frontend` after Plan 11 cutover.

## Validation

- Backend guard first: `uv run --env-file .env.test python -m app.cli
  verify-test-database`; expected disposable SQLite, dev URL rejected. Then
  `uv run --env-file .env.test pytest app/tests/test_auth_service.py
  app/tests/test_local_auth.py app/tests/test_route_authz.py -q`, then full
  `uv run --env-file .env.test pytest`, `uv run ruff check .`,
  `uv run mypy app`, `uv run --env-file .env.test alembic upgrade head`.
- Frontend: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`.
- Root search: `rg -n "Clerk|clerk_|CLERK_" apps scripts .github docs`; only
  approved migration/archive evidence remains.
- Expected: real-cookie tests use no current-user override; zero failures/warnings/
  unexpected skips; collision report fully dispositioned.
- Runtime: bypass-disabled local profile; hosted adapter contract separately.
- Browser: login, expiry, logout-all, pending role, recovery, denied centre.
- Negative browser suite also covers cross-centre access, protected files and local-
  auth production config through Plan 00 smoke harness.
- Delegation tests prove no target/success-audit partial mutation and required denial
  evidence; pending principal proves zero effective permissions.
- Independent QA: reviewer records only; implementer resolves and reruns.

## Recovery

Before each migration record start/end revisions, encrypted backup path/hash and
active auth authority. Stop before switch on mismatch. Restore with
`uv run --env-file .env.test python -m app.cli db restore --input <backup>` in
rehearsal; migrate to recorded start revision, revoke all sessions by security-
version bump, restore prior authority config, then run real-cookie login/revoke/
centre-denial smoke. Success = counts/hashes match, restored authority creates valid
sessions, failed/replaced authority sessions cannot authenticate. Provider removal
last; revert only reviewed dependency/config diff. Never run two authorities or
restore development superuser fallback.

## Artefacts and Interfaces

Identity mapping/collision report, migration revisions, session/API contracts, rate-limit matrix, browser traces, provider-removal search, threat-model QA.

## Foundation Exit Criteria

Local username/password auth passes API, CSRF, migration, role, centre and
logout-all evidence through the real cookie path. Adapter packages stay disabled
until independently approved. Browser QA, durable abuse controls and privileged
assurance move to Plan 16.

## Password Security Baseline

2026-07-30 review result: the original foundation was functional but under-
documented and not strong enough to describe as best-practice complete. Current
code is now aligned to the local-release baseline below; remaining release gates
stay in Plan 16.

- Passwords are not encrypted and are never stored as plaintext. They are stored
  as salted one-way hashes.
- Current storage algorithm: PBKDF2-HMAC-SHA256 via Python `hashlib.pbkdf2_hmac`.
  Each credential has a random 16-byte salt and stores the work factor used for
  verification.
- Current new-password work factor: 600,000 iterations. This matches the OWASP
  Password Storage Cheat Sheet recommendation for PBKDF2-HMAC-SHA256 where PBKDF2
  is selected. A 2026-07-30 development-machine measurement was about 0.067
  seconds per hash, but this is a sanity check only. Release acceptance must use
  Plan 14's declared minimum Windows/macOS hardware; if that target exceeds the
  agreed auth budget, Security/Platform must revisit work factor, algorithm or
  minimum hardware rather than relying on this laptop measurement.
- PBKDF2-HMAC-SHA256 remains the local foundation choice because it is in the
  Python standard library, is FIPS-friendly, avoids native packaging risk for the
  desktop runtime and verifies older hashes because the stored iteration count is
  per credential. OWASP still prefers Argon2id for new systems where available;
  Plan 16 must reassess Argon2id/scrypt versus packaging/FIPS requirements before
  production hardening closes.
- Password selection now follows the NIST/OWASP direction: minimum 15 characters
  for the current password-only local flow, maximum 128 characters to prevent long
  password denial-of-service, no upper/lower/digit/symbol composition rule, all
  characters accepted as submitted, and no silent truncation. Verification keeps a
  larger bounded input cap so older credentials above the new creation maximum can
  still authenticate; anything beyond that safety cap needs admin-mediated reset.
- A small normalised local blocklist rejects obvious service/common passwords,
  blank-like passwords and passwords containing the username. Plan 16 must add an
  approved larger offline compromised/common-password blocklist before production
  release; no hosted breach-check API is allowed for local profiles without
  Privacy/Security approval.
- Verification uses a dummy PBKDF2 calculation for missing credentials and
  `hmac.compare_digest` for constant-time hash comparison.
- No pepper is used in the local foundation. A pepper only helps if stored outside
  the SQLite database and recoverable under approved secret custody; Plan 16 or a
  hosted plan must decide this with backup/restore and rotation evidence.
- Algorithm/version metadata is implicit today apart from the stored iteration
  count. Plan 16 should add explicit algorithm/version storage or a PHC-style
  representation if Argon2id/scrypt or peppered hashes are introduced.

## Final Evidence

Approval links, delivered packages, exact commands/results, changed files, browser evidence, QA disposition, residual risks, skipped checks, recovery proof.

### Local Verification 2026-07-28

- Branch: `feat/local-auth-foundation`.
- Delivered: local identity/session tables; PBKDF2 local credentials; HttpOnly `sims_session`; CSRF token for unsafe cookie requests; login/logout/logout-all/password-change routes; real-cookie auth tests; DB-backed `/users/me`; admin-mediated user provisioning; migrated-user password provisioning CLI; provider-free frontend sign-in/logout/proxy guard; Clerk dependency/config removal.
- Backend checks passed: `uv run --locked ruff check .`; `uv run --locked ruff format --check .`; `uv run --locked mypy app`; `uv run --locked --env-file .env.test pytest`.
- Migration checks passed: `uv run --locked --env-file .env.test python -m app.cli db reset --profile qa`; `uv run --locked --env-file .env.test alembic upgrade head`; `uv run --locked --env-file .env.test alembic downgrade 0031_dev_fixture_marker && uv run --locked --env-file .env.test alembic upgrade head`.
- Frontend checks passed: `npm run lint`; `npm run typecheck`; `npm test`; `npm run build`; `npm run format`.
- Provider search: `apps/` has no runtime Clerk/dev-bypass references; remaining matches are historical migration cleanup/backfill references only.
- Follow-up owner: Plan 16 covers production-grade identity hardening. TOTP/MFA
  and privileged-role reauthorisation are not implemented; login rate limiting is
  in-memory per process; hosted split-domain deployments must set
  `SESSION_COOKIE_DOMAIN` or use same-origin API proxy; trusted-origin enforcement
  and security-event audit coverage are incomplete; browser QA evidence is not
  attached here. Self-service reset-confirm and invitation acceptance are guarded
  stubs, not release-contract flows for the admin-mediated local release.
