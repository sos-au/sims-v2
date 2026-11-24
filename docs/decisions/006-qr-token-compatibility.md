# Decision 006: QR Token Compatibility and Security

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Security, Product, QA
Superseded in part by: Decision 040 (2026-11-08)
Approval evidence: User approved the proposed opaque QR credential contract on 2026-07-30; operational HTTPS details remain governed by Decision 015.

## Decision Requested

Keep existing printed cards usable during migration while making all newly
issued QR credentials opaque, revocable and independent of database IDs.

## Proposed Direction

- Preserve each legacy QR string as a migration alias, not as the new token format.
- Store only a keyed digest of presented tokens where possible.
- Add `qr_token` history with issue, revoke, replacement, reason and card linkage.
- New tokens use at least 128 bits of CSPRNG entropy, preferably 256 bits.
- New QR payload contains an opaque route token, never a member/sevadar ID,
  timestamp or personal data.
- QR resolution requires staff/kiosk authentication and centre policy.
- LAN-only deployment reduces exposure but does not make bearer tokens safe by
  themselves; anyone on the LAN or holding a card can present one.
- Rate-limit resolution and record failed/successful resolution outcomes.

## Compatibility

Resolver order: current opaque token digest, then legacy-token digest. Legacy
aliases can be revoked or retired after all cards are replaced. No new cards use
the legacy encoding.

## Acceptance

- Existing valid cards continue to resolve during migration.
- Invalid, revoked, cross-centre and malformed tokens fail without profile leakage.
- Accidental reset can restore previous token before explicit retirement.
- New cards remain safe if exposed outside the intended LAN.
