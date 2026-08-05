# Identity Security Hardening

Status: Active
Owner: Lead developer
Approvers: Product, Security, Privacy, Architecture, QA
Date: 2026-07-28
Authority/spec: [Spec 01](../../product-specs/01-identity-access.md),
[Decision 001](../../decisions/001-local-provider-neutral-identity.md),
[Decision 014](../../decisions/014-local-offline-and-sso-boundaries.md),
[Threat model](../../threat-models/identity-access.md)
Scope label: security
Approval evidence: User approved Plan 16 on 2026-07-29; common-hosted username merge
readiness deferred from initial release. User set Status Active on 2026-08-04 and
directed creation of the feature branch below. Package 1 implementation started
2026-08-04 (TOTP + privileged assurance). Package 1 local CI evidence recorded
2026-08-04; Package 2 (durable abuse throttling) started after docs catch-up.
Packages 1–2 merged to `main` via PR #68 on 2026-08-04. MFA challenge UI merged
via PR #70 on 2026-08-04. Package 3 branch:
feature/plan16-package3-recovery-provisioning (PR #69).
Feature branch: see package branches above.

## Purpose

Take the Plan 01 local-auth foundation to production-grade privileged assurance:
TOTP step-up, durable abuse throttling, explicit recovery/provisioning policy and
real browser QA evidence.

## Progress

- [x] Product/Security confirm admin-mediated recovery and no invitation flow for
  first local release.
- [x] TOTP red tests and data model accepted.
- [x] Durable throttling red tests accepted.
- [ ] Production password-storage and blocklist review accepted.
- [x] Privileged-role/session reauthorisation and audit tests accepted.
- [x] Common-hosted username namespace and centre-database merge readiness deferred
  from initial release.
- [x] Generic browser runner ownership handed to Plan 18; auth scenarios and evidence
  remain in this plan.
- [x] Admin-mediated recovery package: stubs removed, admin reset API + tests,
  two-admin/break-glass ops requirement recorded.
- [ ] Browser/e2e auth evidence captured before production release.

## Discoveries

- `AuthSession.assurance_level` already existed (default `password`) but was unused
  until Package 1.
- Privileged matrix for Package 1: `user.write`, `user.delete`, `role.assign`,
  `reports.allocation.export`. Enforcement via `require_privileged_permission` on
  user create / role assign / revoke; export checks TOTP after RBAC so denial audit
  for missing export permission is preserved.
- TOTP is stdlib RFC 6238 (SHA-1 / 30s / 6 digits); no pyotp dependency.
- 2026-08-04 Package 1: Alembic `0054_mfa_factors` (`mfa_factor`,
  `mfa_recovery_code`); services `mfa_totp` + `privileged_assurance`; routes
  `GET/POST /auth/mfa/status|enrol/begin|enrol/confirm|challenge`. Green:
  `uv run --locked --env-file .env.test pytest app/tests/test_mfa_totp.py
  app/tests/test_privileged_assurance.py -q` → 7 passed. OpenAPI contracts
  regenerated. Frontend MFA challenge UI deferred to a later package/slice
  (API + session assurance gates ship first).
- 2026-08-04 Package 1 local CI (pre-push catch-up on same SHA): backend disposable
  DB verify, OpenAPI verify, `ruff check`, `ruff format --check`, `mypy app`, full
  `pytest` with `PYTEST_FAIL_ON_SKIP=1` — pass; docs + schema-ref validate — pass;
  frontend `contract:check` / lint / typecheck / test / format / build on
  Node 24.18 + npm 12 — pass. Not run locally: Playwright harness, npm audit, QA
  fixture package, Compose build (covered when a PR opens GitHub Actions).
- Login throttle before Package 2: process-local `_login_attempts` in
  `local_auth.py` (5 attempts / 15 min → 429). No durable table; no source
  fingerprint; no `test_local_auth` rate-limit coverage.
- 2026-08-04 Package 2 first-red baseline: command
  `uv run --locked --env-file .env.test pytest app/tests/test_login_throttle.py -q`
  — `ModuleNotFoundError: No module named 'app.models.login_throttle'` (collection
  error) before implementation.
- 2026-08-04 Package 2 durable throttle implemented: Alembic `0055_login_throttle`,
  model `LoginThrottle`, DB-backed window/count/`locked_until` keyed by
  `username|source_fingerprint`, prune/cap at 10_000 rows, process-local
  `_login_attempts` removed. Login route passes client fingerprint (XFF first
  hop or ASGI host). Green:
  `uv run --locked --env-file .env.test pytest app/tests/test_login_throttle.py
  app/tests/test_local_auth.py -q` → 20 passed. Password blocklist/hash review
  Progress item remains open (Security acceptance).
- 2026-08-04 Packages 1–2 merged (`c8da96e` / PR #68). Package 3 branch
  `feature/plan16-package3-recovery-provisioning` created from latest `main`.
- 2026-08-04 MFA challenge UI merged (`42a4d58` / PR #70): Settings → Security
  enrolment; AppShell challenge dialog; `withTotpStepUp` on role assign/revoke
  and allocation CSV export.
- Recovery before Package 3: stub `POST /auth/password/reset-request|reset-confirm`
  and `POST /auth/invitations/accept` are non-contract; no admin-reset HTTP API;
  host CLI `scripts/set_local_password.py` can set credentials. Frontend already
  points account creation at admins (no forgot-password UI).
- 2026-08-04 Package 3 implemented: deleted stub
  `/auth/password/reset-request|reset-confirm` and `/auth/invitations/accept`;
  added privileged `POST /users/{id}/password` (TOTP + `user.write`) with audit
  + session revoke/`security_version` bump; CLI `set_local_password.py` now
  revokes sessions (host break-glass). Ops acceptance: each centre needs ≥2
  reset-capable admins (`user.write` + TOTP) or approved host CLI break-glass
  with audit/bounded use. Green:
  `uv run --locked --env-file .env.test pytest app/tests/test_admin_password_reset.py -q`
  → 4 passed. Spec 01 API list + threat-model reset/invite row updated.
  OpenAPI regenerated.
- 2026-08-04 Browser/e2e evidence attempt on local macOS 12 host:
  `npm run test:e2e:harness` cannot provision Playwright browsers (`Playwright
  does not support chromium/firefox/webkit on mac12`). Harness setup can start
  runtime containers, but browser launch fails because no executable is
  installable on this host. Evidence capture must run in supported environment
  (GitHub Actions Linux runner / newer macOS host).
- 2026-08-05 review remediation: privileged assurance now expires after ten
  minutes; MFA replay and recovery-code consumption use conditional database
  updates; protected attendance, rotation and sangat-attendance exports have
  separate TOTP-gated permissions; admin password reset enforces every target
  centre scope. Legacy unkeyed recovery hashes are invalidated by migration
  `0062_invalidate_legacy_mfa_recovery_codes`; user-scoped MFA throttling is in
  `0063_user_mfa_throttle`; users must enrol again to receive recovery codes.
  Browser, password blocklist and production recovery evidence remain open.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-04 | Ship Package 1 API/gates before frontend MFA challenge UI. | Spec 01 privileged matrix is backend-enforceable; UI is Package 5/UX slice. | Operators need API/client step-up until UI lands. |
| 2026-08-04 | Package 2 implements DB-backed login throttle first; password blocklist/hash review stays open. | Progress items are separate; blocklist needs Security acceptance beyond code. | Throttle can merge without closing password baseline Progress item. |
| 2026-08-04 | Merge Packages 1–2 before Package 3. | Independently valuable; Package 4 deferred; Package 5 waits on Plan 18. | Privileged TOTP gates live on `main` without MFA UI. |
| 2026-08-04 | Package 3 deletes self-service stubs; adds privileged admin password reset API; CLI remains break-glass. | Product confirmed admin-mediated recovery; stubs implied false contract. | No token/email recovery until a future approved package. |
| 2026-08-05 | Bound privileged assurance and protect sensitive exports. | Review found session-wide TOTP state and read-only export paths. | Existing sessions require fresh step-up after expiry; export permissions and security tests must be rerun. |

## Risks

- `user.id` is the immutable opaque UUID primary key. `username` is a human login
  alias, not an identity key. Separate centre databases can collide on aliases such
  as `admin` only if a future common hosted instance imports multiple local centre
  databases. That merge may be years away and is not certain, so username namespace
  modelling is deferred from initial local release. A later hosted/merge plan must
  handle alias collision reports and audited renames before consolidation.
- Email is optional contact data, so admin-mediated recovery is the release path.
  Each centre needs at least two reset-capable administrators or an approved
  break-glass process; otherwise one forgotten admin password can become a site
  outage.

## Non-goals

- Public self-registration.
- Email invitation onboarding unless Product reverses admin-mediated provisioning.
- Self-service password reset unless Product approves recovery without admin.
- OIDC/SAML/WebAuthn implementation.

## Context and Contracts

- Plan 01 delivered username/password login, server-side cookie sessions, CSRF,
  revocation and provider-free frontend build.
- Plan 01 now documents the local password baseline after 2026-07-30 review:
  PBKDF2-HMAC-SHA256 with 600,000 iterations for new hashes, 16-byte salts,
  15-character minimum, no composition rule and a small local blocklist. This is
  acceptable as a local foundation, not the final production-hardening gate.
- Ordinary local users may sign in with password only until MFA policy is approved.
- Privileged access must require fresh TOTP assurance before role activation and
  sensitive actions. Minimum privileged set: user/security administrators,
  cross-centre/national operators, protected-data exporters, backup/restore
  operators.
- Abuse limits must survive process restart and multiple workers. DB-backed
  throttling is acceptable for local SQLite; cache-backed throttling can be added
  for hosted deployments if a cache becomes part of Compose/runtime.
- Recovery for first local release is admin-mediated: an authorised admin resets or
  creates credentials. Stubbed reset-confirm/invitation endpoints are not release
  contract until Product approves self-service recovery or invite onboarding.
- Login lookup must resolve exactly one active principal in the current database.
  Future common-hosted consolidation must preserve each user's UUID and treat
  username as a mutable alias that can be namespaced during merge without changing
  role assignments or audit subject references.
- Plan 18 owns the generic browser runner, runtime boot probes, artefact format and
  teardown checks. This plan owns sign-in, logout, logout-all, expired-session,
  pending no-access and cross-centre denial scenarios plus Security/QA evidence.

## Ordered Packages

### Package 1: TOTP and Privileged Assurance

Add MFA factor model, TOTP secret enrolment, challenge verification, recovery code
storage, replay protection, factor-change reauthentication and session assurance
state. Enforce TOTP on privileged role activation and sensitive actions. Red tests
first: unchallenged privileged access denied, valid TOTP accepted once, replay
denied, factor change requires current assurance, security-version/session
reauthorisation works.

### Package 2: Durable Abuse Throttling

Replace process-local `_login_attempts` with bounded DB-backed throttle state for
local deployments. Key by username plus source fingerprint where available. Store
window start/count/lock expiry, cap retained rows, clean expired rows, use generic
responses. Red tests first: restart-safe lockout, multi-session consistency,
expiry unlock, bounded table growth, no account-enumeration signal.

Also close password baseline gaps before production release: approve a large
offline compromised/common-password blocklist, keep no-composition passphrase
rules, record hash timing on Plan 14's declared minimum Windows/macOS hardware,
and decide whether PBKDF2 remains required for FIPS/stdlib packaging or whether
Argon2id/scrypt plus algorithm-version storage is acceptable. Add peppering only
if the secret can live outside SQLite with approved custody, rotation, backup and
restore evidence.

### Package 3: Recovery and Provisioning Decision

Confirm admin-mediated recovery. If approved, remove self-service reset/invite
claims from docs/UI and either delete stub routes or mark them internal pending
future scope. Add admin reset path tests if UI/API work is required. If Product
approves self-service recovery or invitations later, create separate token-flow
package with expiry, one-time use, audit, throttling and no user enumeration.
Acceptance must include at least two reset-capable admins per centre or an
approved break-glass path with audit and bounded expiry.

### Package 4: Deferred Username Namespace and Merge Readiness

No immediate release implementation. Before any common hosted instance or centre-
database merge, add a `login_alias`/namespace model or migration rule so aliases can
be renamed without changing immutable `user.id`, role assignments or audit subject
references. Red tests first for that later plan: duplicate alias rejected in one
namespace, same short alias allowed only across approved namespaces, and merge
reconciliation reports alias collisions before import.

### Package 5: Browser and End-to-End Evidence

Consume the Plan 18 generic browser runner for sign-in, logout, logout-all, expired
session, pending no-access user and cross-centre denial. Capture evidence against a
migrated/seeded local profile before production release.

## Validation

- Backend: TOTP, throttle, password blocklist/hash-upgrade, session
  reauthorisation and recovery/provisioning tests pass with real cookie auth path;
  no current-user override outside labelled authorisation unit tests.
- Backend: `uv run --locked ruff check .`, `uv run --locked ruff format --check .`,
  `uv run --locked mypy app`, `uv run --locked --env-file .env.test pytest`.
- Migration: fresh and representative upgrade paths prove new auth tables and
  bounded cleanup are safe on disposable SQLite.
- Frontend: `npm run format`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`.
- Browser/e2e: login, logout, logout-all, expired session, pending no-access and
  cross-centre denial evidence attached to final plan entry.

## Recovery

Disable new privileged gates only by reviewed runtime flag unavailable in
production. If TOTP migration fails, stop before enabling privileged enforcement,
restore backup, revoke sessions by security-version bump and keep Plan 01 password
login as the only active authority. Never run two independent authorities.

## Artefacts and Interfaces

MFA factor model/migration, throttle table/migration, password-storage review,
blocklist evidence, privileged action matrix, security-event records,
recovery/provisioning decision, deferred username merge-risk record, Plan 18
browser-runner handoff, browser/e2e report.

## Final Evidence

Exact commands/results, migration start/end revisions, browser/e2e traces, audit
samples, Security/Product recovery decision, residual risks and skipped checks.
