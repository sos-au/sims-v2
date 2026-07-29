# Decision 015: LAN HTTPS and Card URL Compatibility

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Platform, Security, Centre Operations, QA
Approval evidence: User approved the proposed transport direction on 2026-07-30; hostname, supported-device matrix and migration cutoff remain deferred implementation decisions.

## Decision Requested

Support trusted HTTPS for LAN-only centre deployments and preserve existing HTTP
ID-card URLs so cards do not require mass reprinting.

## Proposed Direction

- Terminate TLS at a supported reverse proxy or local gateway; keep the app
  service on a private local interface.
- Define one stable canonical HTTPS origin per deployment and preserve the full
  card/QR path and opaque token during redirects.
- Keep an HTTP listener on the legacy hostname/port during migration. Return a
  permanent redirect to the canonical HTTPS origin, preserving path and query.
- The legacy listener is a non-authorising bridge: it never resolves the card,
  creates a session or serves profile content. It stores no session credentials;
  it forwards the opaque legacy token only in the `Location` target. Query/path
  values are not logged, and HTTPS token routes remain rate-limited and read-
  policy protected. The unavoidable clear-text legacy request is a time-bounded
  compatibility risk.
- Keep legacy hostname DNS/mDNS resolution working long enough for existing
  cards to reach the redirect. Do not invalidate legacy tokens merely because
  transport changes.
- Do not enable HSTS on a legacy hostname until HTTPS and redirect behaviour are
  proven on supported devices.
- Configure a migration cutoff for issuing new legacy URLs and for token rotation,
  not an automatic break of printed links. The HTTP bridge remains redirect-only
  until all legacy cards are retired/reprinted or an approved retirement mapping
  exists; active HTTPS tokens remain valid. If the bridge is eventually retired,
  the runbook must include an approved mapping/reprint plan and safe post-cutoff
  response. Test continued HTTPS behaviour and the final retirement path.

## Certificate Strategy

Let's Encrypt cannot issue a publicly trusted certificate for `.local` names such
as `sims.sots.local`. Recommended strategy:

1. Use a registered domain controlled by the organisation, map a centre hostname
   through split DNS to the LAN server, and use DNS-01 challenge automation. The
   application remains LAN-only; public inbound HTTP is not required. Apple and
   other client devices trust the normal public certificate chain.
2. Use the same registered-domain/DNS-01 pattern for laptops where the laptop can
   run a local reverse proxy and the centre controls DNS/renewal automation.

Internal CA certificates requiring manual root installation on volunteer devices
are rejected for the supported deployment model. If the organisation cannot
control a registered domain and DNS-01 automation, trusted HTTPS on arbitrary
LAN-only `.local` names is not achievable without changing that constraint.

## Acceptance Evidence

- Existing `http://` card URLs redirect to HTTPS without changing token/path and
  resolve on supported browsers before cutoff; the HTTP hop never authorises or
  exposes profile content, creates a session or logs the token/query. After the
  issuance cutoff, existing links continue redirecting until approved bridge
  retirement; retired tokens cannot resolve on HTTPS.
- New HTTPS links work on LAN without public application exposure.
- Certificate chain is trusted on supported centre devices, including renewal and
  expiry failure behaviour.
- HTTP fallback cannot serve authenticated application content after migration;
  it only redirects or returns a safe maintenance response.
- Old and new URL flows are covered by browser, QR scanner and rollback tests.

## Deferred Implementation Decisions

- Registered domain/DNS ownership and split-DNS provider.
- Supported centre servers, laptops, phones and browsers.
- Canonical registered-domain hostname and migration duration. `sims.sots.local`
  is legacy-only and must not be selected as the canonical certificate hostname.
