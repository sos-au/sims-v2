# QR Compatibility and Security

Status: Approved
Primary scope label: parity/security
Target phase: v1 parity
Authority: `decisions/006-qr-token-compatibility.md`
Approval evidence: User approved Spec 17 with Decision 006 on 2026-07-30; Decision 015 operational details remain deferred.

## Outcome

Existing cards remain useful during migration and new cards use opaque,
revocable tokens that do not expose internal identity.

## Acceptance

- Legacy-token migration report is complete.
- Resolver accepts legacy aliases only for active mapped records.
- New token has sufficient entropy and no PII/ID/timestamp encoding.
- Check-in requires authorised staff/kiosk context and confirmation.
- Existing HTTP card URLs remain resolvable through a transport-preserving redirect
  to the canonical HTTPS origin.
- Rate limits, audit, revocation, replacement and recovery pass.
