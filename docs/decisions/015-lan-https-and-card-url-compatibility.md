# Decision 015: LAN HTTPS and Card URL Compatibility

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Platform, Security, Centre Operations, QA
Approval evidence: User approved the proposed transport direction on 2026-07-30;
deployment-specific hostname, client versions and runtime acceptance evidence
remain unproven until the centre records them.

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

## Implemented deployment facts

The current deployment artefacts implement the following parts of this direction:

- `deploy/Caddyfile` keeps the legacy HTTP hostname as a redirect-only bridge,
  preserves the opaque 28-character QR token in a 308 `Location`, rejects
  encoded legacy QR paths, and discards Caddy HTTP access logs. Compose retains
  bounded container stdout/stderr for operational errors.
- The canonical host redirects HTTP to HTTPS, routes `/api/*` to the backend and
  other paths to the frontend. `deploy/compose.yml` publishes only Caddy ports;
  backend and frontend ports remain private to the Compose network.
- `deploy/setup-host.sh ingress bootstrap staging|production` selects separate
  Caddy staging/production storage and ACME endpoints for Cloudflare DNS-01. The
  configured Cloudflare token is passed only to Caddy. The public `simsctl`
  wrapper does not expose this host bootstrap command.
- `deploy/setup-host.sh mdns start` renders and starts the Avahi service with the
  configured legacy hostname and expected IPv4 address, but its readiness
  resolver uses the host Avahi IPC socket. It cannot validate the service when
  the host daemon is disabled and the container owns a separate runtime socket.
  In that topology, use the pinned container healthcheck and actual per-client
  mDNS/browser tests; do not claim `setup-host.sh mdns start` readiness.
- `deploy/setup-host.sh firewall install` limits IPv4 web and mDNS ingress to
  configured LAN ranges and rejects unexpected IPv6 web listeners during doctor
  checks. These host-only controls are not public `simsctl` commands.

Runtime evidence for a Debian/Proxmox host, PfSense split-DNS override, supported
client matrix, certificate renewal, QR scanner behaviour and LAN-only exposure is
not available in this change. These are acceptance requirements, not passed
results. `sims.sots.local` remains a legacy-only example and is not the
canonical certificate hostname.

## Selected implementation configuration

- Each deployment sets its canonical registered-domain host in
  `SIMS_CANONICAL_HOST` and its legacy printed-link host in `SIMS_LEGACY_HOST`.
  The repository examples are `sims.example.com` and `sims.sots.local`; they are
  documentation values, not a production DNS registration.
- Split-DNS authority is the centre's PfSense DNS Resolver or named domain
  controller. Both configured host names resolve to the centre LAN IPv4 address;
  the final resolver owner records the handoff. The legacy `.local` name is also
  advertised by the containerised Avahi service.
- Cloudflare is the DNS-01 provider. The deployment passes one zone-scoped token
  to Caddy, with separate staging and production ACME storage and CA endpoints.
  The token is not an application or tunnel credential.
- The supported client acceptance classes are macOS, iOS, Windows and Android
  browsers and approved QR scanners. Exact versions and scanner models are
  recorded by runtime acceptance evidence, not inferred from this decision.
- The migration cutoff is policy-based: stop issuing new legacy URLs at canonical
  HTTPS publication, but keep the redirect bridge until every legacy card is
  retired/reprinted or an approved retirement mapping exists. There is no fixed
  duration or automatic bridge shutdown.

Runtime evidence for the actual centre hostname, resolver handoff, supported-device
matrix, certificate renewal, migration cutoff and LAN-only exposure remains an
acceptance requirement. The repository examples do not claim that evidence.
