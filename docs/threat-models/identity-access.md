# Identity and Access Threat Model

Status: Active
Owner: Lead developer
Reviewers: Security, Architecture, QA
Approval evidence: Product owner approval for local-auth foundation, 2026-07-28.

## Assets

Credentials, sessions, MFA factors, recovery codes, identity mappings, user
profiles, role assignments, centre memberships and security events.

## Threats and Controls

| Threat | Required control |
|---|---|
| Credential stuffing | Bounded per-IP/account/global limits, generic responses and telemetry. |
| Offline password-hash cracking | Salted adaptive password hashing, current work-factor evidence, blocklist controls and an upgrade path for algorithm/work-factor changes. |
| Account enumeration | Dummy verifier and timing/status/body equivalence. |
| Session theft/fixation | Opaque server sessions, rotation, Secure/HttpOnly/SameSite, expiry and revocation. |
| CSRF | Token plus trusted-origin checks for unsafe cookie requests. |
| MFA bypass | Factor-change reauthentication, recovery controls and privileged-role gate. |
| Account linking | Provider+subject uniqueness; no email-only linking. |
| Role escalation | Identity adapter cannot assign RBAC; policy resolves from database. |
| Centre crossover | Every selector/mutation/export validates centre ownership. |
| Reset/invite replay | Deferred for local release (no self-service token flows). When Product
  approves self-service recovery/invites: hashed one-use tokens, expiry, atomic
  consumption and bounded attempts. Local recovery uses privileged admin reset
  or host CLI break-glass with session revocation. |
| Provider outage | Local auth remains available; adapters fail with safe typed outcome. |
| Secret leakage | No raw password/token/credential in logs, URLs, cookies or broker payloads. |

## Required Evidence

Exhaustive decision-table tests, real cookie/browser flow, timing and abuse
measurements, session invalidation, two-centre matrix, adapter contract tests,
secret scan and independent QA.
