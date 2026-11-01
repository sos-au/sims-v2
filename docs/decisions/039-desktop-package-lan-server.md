# Decision 039: Desktop package as a LAN server

Status: Accepted
Date: 2026-11-01
Owner: Lead developer
Approvers: Platform, Security, Centre Operations
Amends: [Decision 008](008-desktop-packaging-release-trains.md) — the desktop package
is no longer single-machine only; behind a local reverse proxy it may serve other
devices on the centre network.
Related: [Decision 015](015-lan-https-and-card-url-compatibility.md) — strategy 2,
a laptop or server running a local reverse proxy with a registered-domain certificate.
Approval evidence: approved by the repository owner on 2026-11-01 for Windows servers
that run the desktop package without Docker. Sign-off from the named approvers is not
separately recorded and remains outstanding.

## Decision Requested

States run the Windows desktop package on a server that other users open over the
network. The package fixed the browser's API address to `http://localhost:8000` and
accepted writes only from `http://localhost:3000`, so remote users could not reach the
backend and could not save.

## Decision

- The browser calls the API at the page's own origin (`/api/...`). The packaged web
  server forwards `/api/*` to `http://127.0.0.1:8000`. `NEXT_PUBLIC_API_URL`, when set
  at build time, still overrides this for Docker and server deployments.
- Backend and web interface keep listening on `127.0.0.1` only. Network users reach
  SIMS through a reverse proxy on the same host that terminates HTTPS for the
  registered hostname and forwards to `127.0.0.1:3000`. Binding SIMS to `0.0.0.0` is
  rejected: it serves sessions and personal data over unencrypted HTTP.
- `ALLOWED_ORIGINS` is set like `PUBLIC_APP_ORIGIN`: from `sims-config.env` or `.env`,
  never forced by the launcher or packaged startup. The packaged default stays
  `http://localhost:3000`.
- `TRUSTED_PROXY_IPS=127.0.0.1` is the documented server setting, so the backend reads
  each user's address from the proxy's forwarded header and login throttling stays
  per user.
- Session cookies are `Secure` in production and whenever every allowed origin uses
  HTTPS.

## Consequences

- One package serves a single PC with no configuration, and a server with three
  `sims-config.env` settings plus a reverse proxy.
- The reverse proxy, its certificate and DNS are installed and maintained by the state;
  the package does not ship them.
- Any process on the server can send requests that the backend treats as proxied,
  because the trusted proxy address is loopback.
- A misconfigured `ALLOWED_ORIGINS` rejects every save from the browser; it fails
  closed.

## Alternatives Considered

- Bind backend and web interface to `0.0.0.0`: rejected; no TLS, and the browser still
  needs a reachable API address.
- Build one package per state with that state's API URL: rejected; one package must
  serve every state.
- Require the Docker server deployment: rejected for Windows servers without Docker.
