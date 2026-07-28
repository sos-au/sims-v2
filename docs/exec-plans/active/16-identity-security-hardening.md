# Identity Security Hardening

Status: Draft
Owner: Lead developer
Approvers: Product, Security, Privacy, Architecture, QA
Date: 2026-07-28
Authority/spec: [Spec 01](../../product-specs/01-identity-access.md),
[Decision 001](../../decisions/001-local-provider-neutral-identity.md),
[Decision 014](../../decisions/014-local-offline-and-sso-boundaries.md),
[Threat model](../../threat-models/identity-access.md)
Scope label: security
Approval evidence:
Feature branch:

## Purpose

Take the Plan 01 local-auth foundation to production-grade privileged assurance:
TOTP step-up, durable abuse throttling, explicit recovery/provisioning policy and
real browser QA evidence.

## Progress

- [ ] Product/Security confirm admin-mediated recovery and no invitation flow for
  first local release.
- [ ] TOTP red tests and data model accepted.
- [ ] Durable throttling red tests accepted.
- [ ] Privileged-role/session reauthorisation and audit tests accepted.
- [ ] Username namespace and centre-admin recovery convention accepted before
  provisioning starts.
- [ ] Browser/e2e auth evidence captured before production release.

## Risks

- `user.id` is the immutable opaque UUID primary key. `username` is a human login
  alias, not an identity key, but it is globally unique in the current local-auth
  schema. Separate centre databases can therefore collide on aliases such as
  `admin` when merged later. Before provisioning, agree either a centre-prefixed
  convention such as `<centre-code>.admin`/`<centre-code>.<person>` or add an
  explicit login-alias namespace model with merge reconciliation.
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
- Login lookup must resolve exactly one active principal. If username remains
  global, reject provisioning collisions and document naming rules before users
  memorise handles. If local centre databases may be consolidated, preserve each
  user's UUID and treat username as a mutable alias that can be namespaced during
  merge.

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

### Package 3: Recovery and Provisioning Decision

Confirm admin-mediated recovery. If approved, remove self-service reset/invite
claims from docs/UI and either delete stub routes or mark them internal pending
future scope. Add admin reset path tests if UI/API work is required. If Product
approves self-service recovery or invitations later, create separate token-flow
package with expiry, one-time use, audit, throttling and no user enumeration.
Acceptance must include at least two reset-capable admins per centre or an
approved break-glass path with audit and bounded expiry.

### Package 4: Username Namespace and Merge Readiness

Confirm login-handle policy before provisioning starts. If global usernames stay,
document and test a centre-prefixed convention. If future centre-database merges
are likely, add a `login_alias`/namespace model or migration rule so aliases can
be renamed without changing immutable `user.id`, role assignments or audit
subject references. Red tests first: duplicate alias rejected in one namespace,
same short alias allowed only across approved namespaces, and merge reconciliation
reports alias collisions before import.

### Package 5: Browser and End-to-End Evidence

Add app-level browser/e2e coverage or smoke harness for sign-in, logout,
logout-all, expired session, pending no-access user and cross-centre denial.
Capture evidence against a migrated/seeded local profile before production release.

## Validation

- Backend: TOTP, throttle, session reauthorisation and recovery/provisioning tests
  pass with real cookie auth path; no current-user override outside labelled
  authorisation unit tests.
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

MFA factor model/migration, throttle table/migration, username namespace policy,
privileged action matrix, security-event records, recovery/provisioning decision,
browser/e2e report.

## Final Evidence

Exact commands/results, migration start/end revisions, browser/e2e traces, audit
samples, Security/Product recovery decision, residual risks and skipped checks.
