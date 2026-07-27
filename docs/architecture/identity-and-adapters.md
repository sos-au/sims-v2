# Identity and Adapter Boundary

## Principal Model

The internal user/principal owns profile and active state. Identity accounts,
credentials, sessions and MFA factors are separate records. Provider adapters
resolve authentication; access policy resolves roles and centres.

## Adapter Rules

- Typed input/output contracts only.
- No provider calls inside domain transactions.
- Timeouts and bounded retries on network calls.
- Issuer, audience, nonce, state, signature, expiry and replay validation for
  external protocols.
- No email-only account linking.
- No client-supplied role/centre trust.
- Provider outage returns safe typed result and does not disable local login.

## Assurance

Authentication result carries method and assurance. Privileged role access can
require MFA assurance without coupling role resolution to TOTP/WebAuthn/OIDC.
