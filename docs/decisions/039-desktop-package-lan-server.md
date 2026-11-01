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
- Backend and web interface listen on `0.0.0.0`, so other computers reach SIMS at
  `http://<server-address>:3000` with no extra software. The repository owner accepted
  on 2026-11-01 that this traffic, including passwords and personal data, is
  unencrypted. A reverse proxy on the same host that terminates HTTPS for a registered
  hostname remains the recommended setup and needs no further change.
- Addresses the launcher and the web server connect to stay `127.0.0.1` or
  `localhost`. Windows refuses connections to `0.0.0.0`, so those checks would never
  succeed.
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
  `sims-config.env` settings.
- Every install, including a laptop, now listens on the network. Windows Defender
  Firewall asks on first start whether to allow `sims-backend.exe` and `node.exe`;
  answering for private networks only keeps a laptop closed on public Wi-Fi.
- Without a reverse proxy, anyone on the same network can read SIMS traffic, and
  session cookies are not `Secure`.
- A reverse proxy, its certificate and DNS, when used, are installed and maintained by
  the state; the package does not ship them.
- Any process on the server can send requests that the backend treats as proxied,
  because the trusted proxy address is loopback.
- A misconfigured `ALLOWED_ORIGINS` rejects every save from the browser; it fails
  closed.

## Alternatives Considered

- Keep listening on `127.0.0.1` and require a reverse proxy: recommended for its
  HTTPS, but not required, at the repository owner's direction.
- Build one package per state with that state's API URL: rejected; one package must
  serve every state.
- Require the Docker server deployment: rejected for Windows servers without Docker.
