# Decision 001: Local Provider-Neutral Identity

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Security, Architecture, QA
Accepted: 2026-07-28 local-auth foundation approval.

## Decision Requested

Local server-side auth = only active login before production. External identities via optional provider adapters. No vendor coupling in principal or RBAC model.

## Proposed Direction

- `User` = internal principal + profile.
- `IdentityAccount` links principal to local credential or future external provider subject.
- `AuthSession` stores opaque token digest, expiry, assurance, revocation.
- `AuthenticationAdapter` supports local password, TOTP/WebAuthn, future OIDC/SAML — authorisation unchanged.
- Adapters never assign roles, centres, permissions.
- Local auth invite/provisioning controlled. No public self-registration assumed.

## Alternatives

| Alternative | Decision |
|---|---|
| Continue dual external/local auth | Reject: two authorities, ambiguous runtime behaviour. |
| Keep vendor-specific identity, replace UI only | Reject: schema, migration, deprovisioning stay coupled. |
| Local auth only, no adapter seam | Reject: future MFA/SSO needs another identity rewrite. |
| Local auth plus provider-neutral adapters | Proposed: smallest safe foundation, controlled extension. |

## Consequences

- Needs schema migration + identity reconciliation before deployment.
- Needs password reset, provisioning, abuse controls, MFA policy before privileged production use.
- Privileged role matrix must require TOTP before role activation and sensitive action. Minimum set: system/user/security administrators, cross-centre/national operators, protected-data exporters, backup/restore operators.
- Exception is deny-by-default. Records principal, exact role/actions/profile, reason, compensating controls, independent Security approver, start, <=30-day expiry. No self-approval, no silent renewal. Expired/revoked exception immediately blocks privileged action and reauthorises sessions. Break-glass use one-time, audited, reviewed after use.
- Existing RBAC + centre assignments stay reusable.
- Adds initial abstraction, but keeps provider-specific logic out of domain services and frontend contracts.

## Acceptance Evidence

- Provider-free backend and frontend build.
- No provider-specific code/config/dependency/docs references remain.
- Two-centre auth and access matrix passes.
- Local login, logout, reset, provisioning, CSRF, rate-limit tests pass.
- TOTP adapter + privileged-role matrix approved before privileged production use.
- Tests prove role activation/action denial without MFA, valid challenge, exception scope/expiry/revocation, no self-approval, break-glass audit/review.
