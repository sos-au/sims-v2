# SIMS offline and LAN operations runbook

This runbook covers the Debian host profile in this repository. It is an operator
procedure, not a claim that a centre deployment has passed acceptance. Runtime
validation on a Debian/Proxmox host is not available in this worktree. Host-only
checks on macOS have not been performed and must not be recorded as passed.

The deployment and migration lifecycles are separate:

- `simsctl deploy --database PATH` accepts only an existing, validated current-schema
  SQLite database. During promotion it runs the pinned Alembic `upgrade head`
  maintenance command against the staged copy; it does not import legacy data or
  run the legacy migration workflow.
- Legacy migration is a manual, per-centre process with explicit source and
  destination paths. It is run with `python -m app.legacy_migration` and is not
  called by Compose startup, Caddy, or `simsctl`.

Related contracts: [Local Deployment and Offline Readiness](../docs/product-specs/13-local-deployment-offline.md),
[Data Import, Migration and Reconciliation](../docs/product-specs/11-data-import-migration.md),
[LAN HTTPS decision](../docs/decisions/015-lan-https-and-card-url-compatibility.md), and the
[migration and local deployment threat model](../docs/threat-models/migration-and-local-deployment.md).

## 1. Deployment boundary

The supported topology has one nominated Debian machine owning the SQLite database
and media directory. Caddy is the only HTTP(S) ingress. The frontend and backend
have no published host ports; the backend writes `/data/database.sqlite` and
`/data/media` on the host-owned current data directory. The `legacy-mdns` service
uses host networking so Avahi can advertise the legacy name on the LAN.

The application is LAN-only IPv4. The Compose network is a private IPv4 bridge.
Caddy binds host ports 80 and 443, and Avahi uses UDP 5353. `simsctl firewall
install` permits web traffic only from `SIMS_LAN_CIDRS`, permits SSH only from
`SIMS_ADMIN_CIDR`, permits mDNS only from the configured LAN CIDRs and drops other
input. `simsctl doctor` rejects IPv6 listeners for ports 80 and 443 and checks that
the expected IPv4 address is on `SIMS_LAN_INTERFACE`. Do not add IPv6 publishing or
an Internet-facing firewall exception.

The application is intended for LAN operation without a hosted application
service. Certificate issuance and renewal are separate connected operations:
Caddy uses Cloudflare DNS-01, and `simsctl ingress bootstrap staging|production`
must not be run on a fully disconnected host. This repository does not define
an offline certificate pre-seed, certificate/key mount or renewal procedure.
Complete and evidence ingress bootstrap while connected before removing required
egress; do not claim disconnected renewal readiness.

## 2. Debian host preparation

Use a dedicated Debian host with a local filesystem for the data tree. NFS, CIFS,
SMB, FUSE and SSHFS deployment paths are rejected by `simsctl`. Keep the repository
at `/opt/sims` in the examples below.

Install the host packages using the centre's approved Debian repository process:

```text
Docker Engine and the Docker Compose plugin
avahi-utils
iptables, iptables-persistent (netfilter-persistent)
iproute2, dnsutils, openssl, ca-certificates, coreutils, python3, util-linux (findmnt)
```
Do not run a host `avahi-daemon`: the host-network `legacy-mdns` container owns
UDP 5353. If the package is already installed, stop and disable the host unit
before starting the stack:

```sh
systemctl disable --now avahi-daemon.service
```

Confirm that these commands exist before proceeding:

```sh
for required_command in docker ip iptables iptables-save iptables-restore \
  netfilter-persistent ss dig avahi-resolve-host-name openssl timeout python3 \
  findmnt; do
  command -v "$required_command" >/dev/null 2>&1 || {
    echo "missing required command: $required_command" >&2
    exit 1
  }
done
docker compose version
test -s /etc/ssl/certs/ca-certificates.crt
```

The production Dockerfiles pin their Debian, Python, Node, Caddy and uv image
references by digest. They pin the Python, Node, npm, Caddy, SQLite and tzdata
versions, and verify the SQLite source archive SHA-256. `fonts-dejavu` is
installed from the configured Debian repository without a package digest. Host
packages use the centre's approved Debian repository process; record the
repository source and installed versions in build evidence. The first
`simsctl build` uses Dockerfile network fetches (`--pull`, package indexes and
language package installs). It is therefore a connected build activity, not an
air-gapped image import workflow. Complete and record the build before removing
build egress. This repository has no image export/import command.

## 3. Files, secrets and ownership

The operator boundary is `deploy/simsctl`. It reads only `deploy/.env` (or the
path selected with `SIMSCTL_DEPLOY_DIR`) and rejects shell metacharacters, duplicate
keys, unknown keys, symlinks and permissions broader than `0600`.

The normal layout is:

```text
/opt/sims/deploy/.env                         root-owned, mode 0600
/var/lib/sims/current/database.sqlite         current database, service-owned
/var/lib/sims/current/media/                  current media, service-owned
/var/lib/sims/staging/                        deployment staging
/var/lib/sims/rollback/                       short-lived rollback snapshot
/var/lib/sims/runs/                           bounded migration/deploy run records
/var/lib/sims/retained-migration-evidence/    retained backup evidence
/var/backups/sims/                            encrypted backup archives
/etc/sims/backup-passphrase                   service-owned, mode 0600
/run/lock/simsctl.lock                        operator lock
/var/lib/simsctl/operation.json               durable operation journal
```

Initialise the file as root from `/opt/sims`, keeping the script beside its
Compose file and templates:

```sh
cd /opt/sims
chmod 0755 deploy/simsctl
export PATH=/opt/sims/deploy:$PATH
simsctl init
```

`init` copies `deploy/.env.example`, creates a random application secret, creates
the random backup passphrase at the configured absolute path and applies mode
`0600`. If the passphrase already exists, `init` requires a regular non-symlink file
with exactly mode `0600`. Keep `.env` and the passphrase under separate access
controls. Never paste either value into a ticket, shell transcript or chat.

Edit `/opt/sims/deploy/.env` and set every required key. The template is the source
of the accepted key names and defaults. In particular set:

- `SIMS_CANONICAL_HOST` to the registered organisation hostname used for HTTPS.
- `SIMS_LEGACY_HOST` to the printed-link hostname (the template uses
  `sims.sots.local`; this is legacy-only and is not a certificate name).
- `SIMS_EXPECTED_LAN_IP`, `SIMS_LAN_INTERFACE`, `SIMS_LAN_CIDRS` and
  `SIMS_ADMIN_CIDR` to the actual IPv4 topology.
- `SIMS_ACME_EMAIL` and `SIMS_ACME_CA`. Use the production CA URL and
  `SIMS_ACME_STORAGE_MODE=production` only after staging succeeds.
- `SIMS_CLOUDFLARE_API_TOKEN` to a token for one DNS-01 zone only. Grant the
  minimum Cloudflare permissions needed by the DNS provider (`Zone.DNS:Edit` and
  `Zone.Zone:Read` for that zone); do not grant account-wide or unrelated-zone
  access. Store separate staging and production tokens when those are separate
  environments, rotating the single configured value between controlled runs.
- `SIMS_APP_REVISION`, data/backup paths, service identity and the bounded byte/file
  limits. `SIMS_SCHEMA_REVISION` must remain
  `0127_restricted_auth_sessions` for this release.

The service identity is fixed at UID/GID `10001`. Do not change `SIMS_UID` or
`SIMS_GID`; `simsctl` rejects another identity. Do not place the data or backup
paths inside one another. The operator creates directories with mode `0700` and
service ownership.

## 4. DNS, PfSense and mDNS

Use the per-centre values in `deploy/.env`. The repository template records
`SIMS_CANONICAL_HOST=sims.example.com`, `SIMS_LEGACY_HOST=sims.sots.local` and
`SIMS_EXPECTED_LAN_IP=192.0.2.20` as documentation-only examples; replace all
three with the approved centre values before operation. In PfSense DNS Resolver,
create these two host overrides with the same approved LAN IPv4 address:

```text
<SIMS_CANONICAL_HOST>  A  <SIMS_EXPECTED_LAN_IP>
<SIMS_LEGACY_HOST>     A  <SIMS_EXPECTED_LAN_IP>
```

The centre network owner must hand the final DNS authority to the named PfSense or
domain-controller owner and record which resolver answers client queries. Do not
leave competing DHCP/DNS authorities active. Do not create PfSense/router NAT or
port forwards for 80, 443 or 5353; do not publish a public AAAA record; keep the
Cloudflare record DNS-only with no proxy, Tunnel or Access route. The host firewall
cannot undo upstream exposure.

The legacy `.local` name is also advertised by Avahi; it is not suitable for the
public certificate.

On the Debian host, build the pinned images before starting any service. The mDNS
container renders `deploy/mdns/avahi-daemon.conf` and `hosts.template` from
`SIMS_EXPECTED_LAN_IP`, `SIMS_LEGACY_HOST` and `SIMS_LAN_INTERFACE`. Start it and
poll its healthcheck to a bounded healthy result:

```sh
set -eu
cd /opt/sims
simsctl build
COMPOSE_PROJECT=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_COMPOSE_PROJECT=")))' deploy/.env)
test -n "$COMPOSE_PROJECT"
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" up -d --no-deps legacy-mdns
MDNS_CONTAINER=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps -q legacy-mdns)
test -n "$MDNS_CONTAINER"
attempt=1
status=starting
while test "$attempt" -le 30; do
  status=$(docker inspect --format '{{.State.Health.Status}}' "$MDNS_CONTAINER")
  case "$status" in
    healthy) break ;;
    starting) sleep 2 ;;
    unhealthy) echo "legacy-mdns healthcheck failed" >&2; exit 1 ;;
    *) echo "legacy-mdns returned unknown health status: $status" >&2; exit 1 ;;
  esac
  attempt=$((attempt + 1))
done
test "$status" = healthy
```

The pinned host-network `legacy-mdns` container runs `avahi-daemon` and owns UDP
5353. The image does not include `avahi-resolve-host-name`, so no container-side
resolver command is provided. `simsctl mdns start` starts the container but then
uses the host Avahi IPC socket; it is not usable while the host daemon is
disabled. Acceptance must use the actual per-client mDNS and browser tests below.

Test from each supported client class (macOS, iOS, Windows and Android), not only
from the Debian host. Use the actual unicast DNS and mDNS paths; do not use
`curl --resolve`, a hosts-file override or a fixed IP in place of DNS:

1. On the client, resolve `<SIMS_CANONICAL_HOST>` through the centre resolver and
   open `https://<SIMS_CANONICAL_HOST>/` in the supported browser. The A answer
   must be `SIMS_EXPECTED_LAN_IP` and the certificate must be trusted.
2. Resolve `<SIMS_LEGACY_HOST>` through the client's mDNS implementation and open
   `http://<SIMS_LEGACY_HOST>/qr_code/AAAAAAAAAAAAAAAAAAAAAAAAAAAA` with a
   non-sensitive 28-character test token. The response must redirect to the
   canonical HTTPS check-in route without profile content.
3. For command-capable clients, record the real resolver result. For example,
   macOS can use `dscacheutil -q host -a name <SIMS_CANONICAL_HOST>` and
   `dns-sd -G v4 <SIMS_LEGACY_HOST>`; Windows can use
   `Resolve-DnsName <SIMS_CANONICAL_HOST>` and the browser/scanner mDNS path.
   iOS and Android results must come from the actual Safari/Chrome or approved
   QR-scanner flow, not from a host-side lookup.
4. Check secure-DNS settings on every client. Disable browser DoH, Android Private
   DNS or equivalent only under the approved centre policy, or configure a tested
   exception so split DNS and `.local` mDNS remain authoritative. Record the
   setting, resolver, A answer, browser/scanner and result. A secure-DNS path that
   bypasses PfSense or cannot resolve mDNS is a failed client test.

Record the client OS and version, browser/scanner, network, timestamp, resolved
IPv4 address and result. A macOS host-only result is not a Debian/LAN acceptance
result.

## 5. Build and start the stack

Run checks in this order. Stop on the first failure and retain the safe error
output; do not work around a rejected path, schema, network or listener.

```sh
cd /opt/sims
simsctl build
simsctl firewall install
```

`simsctl build` runs `docker compose build --pull --quiet` and prints the image ID
for Caddy, mDNS, frontend and backend. Record those IDs with the application
revision. The firewall command updates `SIMSCTL-WEB` in Docker's `DOCKER-USER`
chain and `SIMSCTL-INPUT` in `INPUT`, saves `/etc/iptables/rules.v4` and reloads
persistent rules. It restores the previous rules if an installation step fails.

Start the frontend and backend with the Compose file. There is intentionally no
`up` subcommand in `simsctl`:

```sh
COMPOSE_PROJECT=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_COMPOSE_PROJECT=")))' deploy/.env)
test -n "$COMPOSE_PROJECT"
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" up -d frontend backend
```

The command reads `SIMS_COMPOSE_PROJECT` from the validated `.env` without
evaluating shell code.
Bootstrap Caddy
only after DNS and the firewall are ready. Staging uses a separate Caddy data and
config volume from production and the Let's Encrypt staging directory:

```sh
COMPOSE_PROJECT=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_COMPOSE_PROJECT=")))' deploy/.env)
test -n "$COMPOSE_PROJECT"
CANONICAL_HOST=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_CANONICAL_HOST=")))' deploy/.env)
simsctl ingress bootstrap staging
openssl s_client -connect "${CANONICAL_HOST}:443" \
  -servername "${CANONICAL_HOST}" -showcerts </dev/null 2>/dev/null \
  | openssl x509 -noout -issuer -subject
```

Inspect the served staging issuer and chain, then test the canonical HTTPS route
and legacy redirect from every required LAN client. Staging trust failure is
expected; a missing staging issuer or an incomplete chain is not. Stop Caddy
before changing mode because bootstrap refuses an active Caddy service:

```sh
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy
```

Change `.env` to `SIMS_ACME_STORAGE_MODE=production` and the production
`SIMS_ACME_CA`, then run:

```sh
simsctl ingress bootstrap production
openssl s_client -connect "${CANONICAL_HOST}:443" \
  -servername "${CANONICAL_HOST}" \
  -verify_return_error -verify_hostname "${CANONICAL_HOST}" \
  -CAfile /etc/ssl/certs/ca-certificates.crt </dev/null
```

The production command must show a trusted chain and the expected production
issuer. The mode change selects different Caddy data/config volume names; inspect
the Compose configuration and served certificate to confirm that staging state was
not reused. It uses Cloudflare DNS-01 and does not open inbound public HTTP for the
challenge.

Check the full non-mDNS state:

```sh
simsctl status
```

With the host `avahi-daemon` disabled, `simsctl doctor` and `simsctl mdns start`
use the host Avahi IPC socket while the container has a separate runtime socket.
Their host mDNS check therefore fails on this layout even when the pinned
container healthcheck is healthy. Do not require or claim a post-start
`simsctl doctor` pass. Use the container healthcheck and the supported
per-client mDNS/browser tests below; acceptance remains unchecked until those
runtime checks pass.

## 6. HTTPS, redirects and logging controls

Caddy is configured in `deploy/Caddyfile` as follows:

- `http://SIMS_LEGACY_HOST/qr_code/<28-character-token>` returns a 308 redirect to
  `https://SIMS_CANONICAL_HOST/check-in?token=<token>`.
- Encoded legacy QR paths and other legacy paths return 404.
- Canonical HTTP preserves the path and query while returning a 308 HTTPS redirect.
- Arbitrary HTTP host headers return 404.
- The canonical HTTPS host sends `/api/*` to the backend and other paths to the
  frontend.

The legacy listener does not authorise, resolve a profile, create a session or serve
profile content. Caddy's HTTP access logs are configured with `output discard`, so
normal redirect paths, queries and opaque tokens are not written as access logs.
Compose still retains container stdout/stderr in bounded `json-file` logs; errors
may be visible through `simsctl logs caddy`. `simsctl logs [service]` bounds output
to 200 lines and redacts recognised token, secret, passphrase, password,
credential, API-key and session fields. Review output before sharing it and never
add a token or secret to a diagnostic command.

### Legacy URL issuance cutoff and retirement

The shipped Caddy configuration has no automatic issuance cutoff and no
bridge-retirement switch. Treat the cutoff as an operator-approved maintenance
change in the system that issues cards or QR codes:

1. The centre owner approves a change record with the effective UTC time, issuer
   owner, old and new host policy, and the rollback owner.
2. At that time, stop issuing new `SIMS_LEGACY_HOST` URLs. Do not remove the
   Caddy bridge. Existing cards must continue to receive the 308 redirect until
   each card is reprinted, retired, or covered by an approved retirement map.
3. Record the issuance setting, active-card inventory, reprint or retirement
   evidence, and the change identifier. The evidence must not contain raw
   tokens.
4. After the owner approves bridge retirement, apply a reviewed Caddy
   configuration change that makes the legacy host return a safe 404 before
   any frontend or backend route. Keep the canonical HTTPS route unchanged.
   Unknown or malformed legacy paths must remain 404; they must never fall
   through to application content.
5. From one macOS, iOS, Windows and Android client, test the canonical route,
   one retired legacy URL, and one malformed legacy URL. Record DNS, mDNS,
   HTTP status, redirect location without the token value, and the deployed
   Caddy configuration digest.

If a post-cutoff test shows an active card no longer works, stop the retirement
change and restore the last approved redirect-only Caddy configuration. Re-run
the client tests, record the rollback owner and time, and keep the bridge in
place while the card is reprinted or mapped. There is no automatic rollback.
Runtime evidence for a completed cutoff or retirement is not available in this
worktree.


## 7. Selecting a validated database

`deploy` is a deployment selector, not the legacy migration runner. The selected
source must be an absolute regular non-symlink file outside the managed data and
backup trees. It must have no SQLite sidecars and must pass `PRAGMA integrity_check`
with exactly one `alembic_version` row at `0127_restricted_auth_sessions`.
`simsctl deploy` enforces these database and path checks only; it does not inspect
a migration publication receipt, owner approval or runtime evidence.

Before selection, obtain the centre owner's approval and verify the matching
`publish-check` receipt, destination digest and runtime evidence. Record those
references with the deployment change, stop writers if the source is currently in
use, and obtain a reviewed checksum. Complete the published media handoff below
before activation.
The combined media handoff requires an existing current database because
`simsctl backup` cannot create an archive without one. Check
`/var/lib/sims/current/database.sqlite` before starting the handoff. A first
deployment with no current database is outside this transaction: do not call
`simsctl backup` or archive restore, and keep first-deployment acceptance blocked
until a separate approved procedure covers its database, media and recovery
evidence.

### Published media handoff

`simsctl deploy` promotes and validates SQLite only. It does not copy media from
the migration publication. Before activation, the authorised publication process
must provide a current-schema database, a published media tree and its sealed
run manifest:

```sh
set -eu
RELEASE_ID=RELEASE_ID
PUBLISHED_RUN="/data/centres/CENTRE/published-runs/PUBLISHED_RUN_ID"
PUBLISHED_DB="/data/centres/CENTRE/published/${RELEASE_ID}/database.sqlite"
PUBLISHED_MEDIA="/data/centres/CENTRE/published/${RELEASE_ID}/media"
test -f "$PUBLISHED_RUN/candidate-manifest.json"
test -f "$PUBLISHED_DB"
test -d "$PUBLISHED_MEDIA"
test ! -L "$PUBLISHED_MEDIA"
EXPECTED_DB_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["database_sha256"])' "$PUBLISHED_RUN/candidate-manifest.json")
ACTUAL_DB_DIGEST=$(sha256sum "$PUBLISHED_DB" | cut -d" " -f1)
test "$ACTUAL_DB_DIGEST" = "$EXPECTED_DB_DIGEST"
DB_DIGEST_EVIDENCE="/data/centres/CENTRE/receipts/${RELEASE_ID}.database-sha256"
test ! -e "$DB_DIGEST_EVIDENCE" && test ! -L "$DB_DIGEST_EVIDENCE"
printf '%s  %s\n' "$ACTUAL_DB_DIGEST" "$PUBLISHED_DB" > "$DB_DIGEST_EVIDENCE"
chmod 0400 "$DB_DIGEST_EVIDENCE"
```

Verify that the published media manifest and media tree match the sealed
candidate manifest before stopping the service. `media_manifest_sha256` covers
`media-manifest.jsonl`; `media_sha256` and `media_file_count` use the migration
runner's `_media_tree_digest` contract for the deployed tree:

```sh
python3 - "$PUBLISHED_RUN/candidate-manifest.json" "$PUBLISHED_MEDIA" \
  "$PUBLISHED_RUN/media-manifest.jsonl" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
root = Path(sys.argv[2])
media_manifest = Path(sys.argv[3])
expected_manifest_digest = manifest.get("media_manifest_sha256")
expected_digest = manifest.get("media_sha256")
expected_count = manifest.get("media_file_count")
if not isinstance(expected_manifest_digest, str):
    raise SystemExit("candidate manifest has no media manifest digest")
if not isinstance(expected_digest, str) or not isinstance(expected_count, int):
    raise SystemExit("candidate manifest has no media tree digest")
if not media_manifest.is_file() or media_manifest.is_symlink():
    raise SystemExit("published media manifest is unsafe")
manifest_hash = hashlib.sha256()
with media_manifest.open("rb") as stream:
    for chunk in iter(lambda: stream.read(1_048_576), b""):
        manifest_hash.update(chunk)
if manifest_hash.hexdigest() != expected_manifest_digest:
    raise SystemExit("published media manifest does not match candidate")
if not root.is_dir() or root.is_symlink():
    raise SystemExit("published media root is unsafe")

def media_tree_digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    count = 0
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise SystemExit(f"media symlink: {item}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise SystemExit(f"media member is not a regular file: {item}")
        relative = item.relative_to(path).as_posix().encode()
        file_digest = hashlib.sha256()
        with item.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1_048_576), b""):
                file_digest.update(chunk)
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(file_digest.digest())
        count += 1
    return digest.hexdigest(), count

actual_digest, actual_count = media_tree_digest(root)
if (actual_digest, actual_count) != (expected_digest, expected_count):
    raise SystemExit("published media does not match candidate manifest")
PY
```

Stage the verified tree into a fresh same-filesystem path. The destination must
be absent; never copy into an existing deployment media directory:

```sh
SIMS_DATA_DIR=/var/lib/sims
MEDIA_STAGE="${SIMS_DATA_DIR}/staging/media-${RELEASE_ID}"
CURRENT_MEDIA="${SIMS_DATA_DIR}/current/media"
ROLLBACK_MEDIA="${SIMS_DATA_DIR}/rollback/media-${RELEASE_ID}"
FAILED_MEDIA="${SIMS_DATA_DIR}/rollback/failed-media-${RELEASE_ID}"
set -eu
test -f "${SIMS_DATA_DIR}/current/database.sqlite"
PREVIOUS_MEDIA_STATE=unknown
COMPOSE_PROJECT=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_COMPOSE_PROJECT=([A-Za-z0-9_-]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
test -n "$COMPOSE_PROJECT"
MEDIA_PHASE="${SIMS_DATA_DIR}/operation/media-release-${RELEASE_ID}.json"
install -d -m 0700 "${SIMS_DATA_DIR}/operation"
write_media_phase() {
  phase=$1
  python3 - "$MEDIA_PHASE" "$RELEASE_ID" "$phase" "$PUBLISHED_DB" "$PUBLISHED_MEDIA" "$PREVIOUS_MEDIA_STATE" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
payload = {
    "release_id": sys.argv[2],
    "phase": sys.argv[3],
    "database": sys.argv[4],
    "media": sys.argv[5],
    "previous_media_state": sys.argv[6],
}
fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, 0o400)
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
PY
}
disable_restarts() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  if test -n "$containers"; then
    env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
      docker update --restart=no $containers
  fi
}
enable_restarts() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  if test -n "$containers"; then
    env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
      docker update --restart=unless-stopped $containers
  fi
}
assert_restarts_disabled() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  for container in $containers; do
    test "$(docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
  done
}
test ! -e "$MEDIA_STAGE" && test ! -L "$MEDIA_STAGE"
test ! -e "$ROLLBACK_MEDIA" && test ! -L "$ROLLBACK_MEDIA"
test ! -e "$FAILED_MEDIA" && test ! -L "$FAILED_MEDIA"
mkdir -m 0500 -- "$MEDIA_STAGE"
cp -a --no-preserve=ownership "$PUBLISHED_MEDIA"/. "$MEDIA_STAGE"/

chown -R 10001:10001 "$MEDIA_STAGE"
find "$MEDIA_STAGE" -type d -exec chmod 500 {} +
find "$MEDIA_STAGE" -type f -exec chmod 400 {} +
write_media_phase staged
```

Run the preceding exact manifest check again with `"$MEDIA_STAGE"` as its
second argument and the same candidate manifest and `media-manifest.jsonl` as
its first and third arguments. Do not continue unless both checks return
success. After `write_media_phase media-promoted`, repeat the check with
`"$CURRENT_MEDIA"` as the second argument before database deployment.
Under the approved operator/TOTP gate, stop all services before creating a
verified pre-change backup. `simsctl backup` requires `current/media`; if it is
absent, create an empty service-owned directory first. The backup records
no-media as an empty media tree, not as an absent path:

```sh
if test -e "$CURRENT_MEDIA" || test -L "$CURRENT_MEDIA"; then
  test -d "$CURRENT_MEDIA" && test ! -L "$CURRENT_MEDIA"
  PREVIOUS_MEDIA_STATE=present
else
  install -d -o 10001 -g 10001 -m 0700 "$CURRENT_MEDIA"
  PREVIOUS_MEDIA_STATE=empty
fi
write_media_phase media-state-recorded
disable_restarts
assert_restarts_disabled
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend
test -z "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)"
write_media_phase services-stopped
BACKUPS_BEFORE=$(mktemp)
BACKUPS_AFTER=$(mktemp)
find /var/backups/sims -maxdepth 1 \( -type f -o -type l \) \
  -name 'sims-backup-*.zip' -print | sort > "$BACKUPS_BEFORE"
if ! simsctl backup; then
  rm -f -- "$BACKUPS_BEFORE" "$BACKUPS_AFTER"
  exit 1
fi
find /var/backups/sims -maxdepth 1 \( -type f -o -type l \) \
  -name 'sims-backup-*.zip' -print | sort > "$BACKUPS_AFTER"
NEW_BACKUPS=$(comm -13 "$BACKUPS_BEFORE" "$BACKUPS_AFTER")
rm -f -- "$BACKUPS_BEFORE" "$BACKUPS_AFTER"
test -n "$NEW_BACKUPS"
test "$(printf '%s\n' "$NEW_BACKUPS" | wc -l | tr -d ' ')" -eq 1
PREVIOUS_ARCHIVE="$NEW_BACKUPS"
test -f "$PREVIOUS_ARCHIVE" && test ! -L "$PREVIOUS_ARCHIVE"
case "$PREVIOUS_ARCHIVE" in
  /var/backups/sims/sims-backup-*.zip) ;;
  *) echo "new backup has an unsafe path" >&2; exit 1 ;;
esac
PREVIOUS_ARCHIVE_NAME=$(basename -- "$PREVIOUS_ARCHIVE")
case "$PREVIOUS_ARCHIVE_NAME" in
  sims-backup-*.zip) ;;
  *) echo "new backup has an unsafe basename" >&2; exit 1 ;;
esac
simsctl backup verify "$PREVIOUS_ARCHIVE_NAME"
disable_restarts
assert_restarts_disabled
test -z "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)"
write_media_phase services-stopped
```

Keep the old media in place while `simsctl deploy` promotes the database. This
ensures that its internal backup contains the old database and old media, rather
than a mixed state:

```sh
had_current=1
test "$PREVIOUS_MEDIA_STATE" = present || test "$PREVIOUS_MEDIA_STATE" = empty
test -d "$CURRENT_MEDIA" && test ! -L "$CURRENT_MEDIA"
write_media_phase database-ready
if ! simsctl deploy --database "$PUBLISHED_DB"; then
  disable_restarts
  assert_restarts_disabled
  write_media_phase database-promotion-failed
  write_media_phase rolled-back
  exit 1
fi
disable_restarts
assert_restarts_disabled
test -z "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services backend)"
write_media_phase database-deployed
```

After the database deployment succeeds, move the old media to rollback storage
and promote the fresh tree with same-filesystem renames. If media promotion
fails, restore `PREVIOUS_ARCHIVE_NAME`, which is the coherent pre-change
database/media archive:

```sh
if ! mv -- "$CURRENT_MEDIA" "$ROLLBACK_MEDIA"; then
  write_media_phase media-promotion-failed
  if ! simsctl restore "$PREVIOUS_ARCHIVE_NAME"; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  write_media_phase rolled-back
  exit 1
fi
write_media_phase rollback-retained
if ! mv -- "$MEDIA_STAGE" "$CURRENT_MEDIA"; then
  write_media_phase media-promotion-failed
  if ! mv -- "$ROLLBACK_MEDIA" "$CURRENT_MEDIA"; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  if ! simsctl restore "$PREVIOUS_ARCHIVE_NAME"; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  write_media_phase rolled-back
  exit 1
fi
chown -R 10001:10001 "$CURRENT_MEDIA"
find "$CURRENT_MEDIA" -type d -exec chmod 700 {} +
find "$CURRENT_MEDIA" -type f -exec chmod 600 {} +
write_media_phase media-promoted
write_media_phase database-promoted
```
Current `simsctl deploy` behaviour is a blocking limitation: even when the
backend was stopped and `restart=no`, it starts the backend for a health check
and stops it before returning. The stop-state check above proves only that the
backend is stopped at handoff; it cannot prove that no transient start occurred.
Do not record this transaction as accepted or start the stack until an
implementation or runtime control provides a no-start database promotion path.

Only after both database deployment and media promotion succeed, and after
`disable_restarts` has been run again for any containers recreated by
`simsctl deploy`, start the frontend, backend and ingress using the
environment-sanitised commands in section 5 and the ingress procedure in
section 6. Start services only after the `database-promoted` marker and the
database/media digest checks. Run the LAN client and media smoke tests, then
keep the same shell session and record the durable marker. Reapply the normal
restart policy only after the marker is active:

```sh
disable_restarts
assert_restarts_disabled
write_media_phase active
enable_restarts
```

If activation or health fails, keep services stopped and record the failure before
rolling back. An existing deployment with no media uses an empty `CURRENT_MEDIA`
directory because the backup contract requires that directory. The rollback
archive therefore restores an empty media tree; it never represents an absent
path:

```sh
write_media_phase activation-failed
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend
if ! mv -- "$CURRENT_MEDIA" "$FAILED_MEDIA"; then
  write_media_phase media-rollback-failed
  exit 1
fi
if ! mv -- "$ROLLBACK_MEDIA" "$CURRENT_MEDIA"; then
  write_media_phase media-rollback-failed
  exit 1
fi
if ! simsctl restore "$PREVIOUS_ARCHIVE_NAME"; then
  write_media_phase media-rollback-failed
  exit 1
fi
write_media_phase rolled-back
```

Check each move and keep rollback media and failure evidence until the owner
records acceptance; do not delete or merge either tree by hand.

The media phase marker at `MEDIA_PHASE` is durable but is not part of the
`simsctl` operation journal. Its phases are `media-state-recorded`, `staged`,
`services-stopped`, `rollback-retained`, `media-promoted`, `database-promoted`,
`active`, `activation-failed`, `media-promotion-failed`,
`database-promotion-failed`, `rolled-back` and `media-rollback-failed`. The
`previous_media_state` field records `present` or `empty`; the backup contract
does not represent an absent media path. If the host stops or a command fails,
do not restart any service automatically. Read the marker and `simsctl status`,
rerun the exact media manifest check against `CURRENT_MEDIA`, and compare the
current database digest with the candidate manifest. A deliberate start or
restart is permitted only when the marker is `database-promoted` or `active` and
the database release, database digest, media release and media digest/count all
match the approved publication record. If they do not match, keep services
stopped, preserve the marker and evidence, and perform the approved database and
media rollback.


The deploy step copies the candidate database to same-filesystem staging,
creates a rollback snapshot of the current database, checkpoints and validates
the staged database, backs up the existing state when present, promotes the
candidate atomically and waits for backend health. It restores the previous
database and service state when a checkpoint, migration, validation, promotion
or health step fails. The operation journal at `/var/lib/simsctl/operation.json`
supports recovery after interruption; it does not manage the media handoff.

Do not pass a v1 database, a legacy source database, a live database with sidecars,
or a database from `/var/lib/sims` or `/var/backups/sims`. Do not start the stack
with a legacy database and expect startup migration.

Run migration on a controlled migration workstation or disposable target. Keep the
source database, source media and destination outside the managed deployment trees.
Before `inspect` or `snapshot`, stop the source application and every worker that
can write the database or media. Confirm the source service is stopped, no writer
holds the files, and SQLite has no `-wal`, `-shm` or `-journal` sidecars. Keep the
source workspace read-only for the migration run; the CLI rejects sidecars but
cannot quiesce a live source. Use one immutable snapshot and one disposable
rehearsal run directory per centre. Snapshot evidence is sealed read-only;
rehearsal output is sealed read-only evidence (run mode `0500`, directories and
files `0400`) and cannot pass `publish-check`. Keep any authorised sealed final
run in a separate run path. The commands require explicit source and destination
arguments:

The migration CLI accepts dedicated external paths, but `simsctl deploy` rejects
the `/srv` tree and the managed `/var/lib/sims` and `/var/backups/sims` trees.
Use a local filesystem handoff root such as `/data/centres/CENTRE`: it is not a
blocked root, has dedicated path components and must contain no symlinked
components. Create it with restricted ownership before the run:

```sh
test ! -L /data
test ! -L /data/centres
test ! -L /data/centres/CENTRE
sudo install -d -o "$(id -u)" -g "$(id -g)" -m 0700 /data/centres/CENTRE
install -d -m 0700 /data/centres/CENTRE/source \
  /data/centres/CENTRE/runs /data/centres/CENTRE/targets \
  /data/centres/CENTRE/protected-bundles /data/centres/CENTRE/imported \
  /data/centres/CENTRE/published-runs /data/centres/CENTRE/published \
  /data/centres/CENTRE/receipts
```

The migration workstation must use the repository CI toolchain pin:
`UV_VERSION=0.12.0`. Keep this workstation separate from the Debian deployment
host. Install and verify `uv` before running any migration command:

```sh
python3 -m pip install --user --upgrade uv==0.12.0
export PATH="$HOME/.local/bin:$PATH"
test "$(uv --version | cut -d' ' -f2)" = "0.12.0"
```

Then run the inspection, immutable snapshot and disposable rehearsal sequence:

```sh
cd /opt/sims/apps/backend
uv run python -m app.legacy_migration inspect \
  --source-db /data/centres/CENTRE/source/database.sqlite \
  --source-media /data/centres/CENTRE/source/media

uv run python -m app.legacy_migration snapshot \
  --source-db /data/centres/CENTRE/source/database.sqlite \
  --source-media /data/centres/CENTRE/source/media \
  --run-path /data/centres/CENTRE/runs/SNAPSHOT_ID

uv run python -m app.legacy_migration rehearse \
  --source-db /data/centres/CENTRE/runs/SNAPSHOT_ID/source.sqlite \
  --source-media /data/centres/CENTRE/runs/SNAPSHOT_ID/source-media \
  --run-path /data/centres/CENTRE/runs/REHEARSAL_ID \
  --destination-db /data/centres/CENTRE/targets/REHEARSAL_ID/database.sqlite \
  --application-revision APP_REVISION


uv run python -m app.legacy_migration report \
  --run-path /data/centres/CENTRE/runs/REHEARSAL_ID
```

### Migration archive passphrase

The `--archive` option is optional. If used, `--passphrase-file` is mandatory
and the file must be a regular, non-empty, owner-readable-only file. The
migration CLI does not provision this file. Create it before `rehearse` on the
migration workstation, or use a passphrase supplied by the named custodian:

```sh
set -eu
sudo install -d -o "$(id -u)" -g "$(id -g)" -m 0700 /etc/sims
umask 077
temporary=$(mktemp /etc/sims/.migration-passphrase.XXXXXX)
cleanup() { rm -f -- "$temporary"; }
trap cleanup EXIT HUP INT TERM
openssl rand -hex 32 >"$temporary"
value=$(tr -d '\n' <"$temporary")
test "${#value}" -eq 64
case "$value" in
  ''|*[!0123456789abcdef]*) exit 1 ;;
esac
test "$(wc -c <"$temporary")" -eq 65
test "$(stat -c '%a' "$temporary")" = "600"
target=/etc/sims/migration-passphrase
if test -e "$target" || test -L "$target"; then
  echo "refusing to overwrite existing migration passphrase: $target" >&2
  exit 1
fi
mv -- "$temporary" "$target"
trap - EXIT HUP INT TERM
```

Verify the file before use:

```sh
test -f /etc/sims/migration-passphrase
test -s /etc/sims/migration-passphrase
test "$(stat -c '%a' /etc/sims/migration-passphrase)" = "600"
```

Keep one encrypted recovery copy with the named centre custodian, separate
from the source run, exported ZIP and deployed host. Record the custodian,
storage location, access approval, recovery test date and retention expiry,
but never record the passphrase value. The setup refuses to overwrite an
existing passphrase. For a rotation, obtain owner approval first, record the
old archive impact and custody decision, preserve the old passphrase for any
archives that remain recoverable, and only then remove the old target and run
the setup again. The encrypted retired archive cannot be recovered if this
passphrase is lost. Runtime custody and recovery evidence is not available in
this worktree.

`snapshot` creates an immutable evidence run at `SNAPSHOT_ID`, including
`source.sqlite`, `source-media/`, `source-manifest.json` and
`media-manifest.json`. It must use a different run path from `rehearse`. It does
not alter the source; the later rehearsal explicitly uses the immutable
`source.sqlite` and `source-media/` outputs. `rehearse` creates a fresh disposable
target and does not publish it. It can also create an AES-256 encrypted retired
archive when `--archive` and `--passphrase-file` are provided. The retained
rehearsal directory remains sealed read-only evidence (run mode `0500`, directories
and files `0400`); its final report contains the mapped source comparison and
reconciliation result. Its target is at
`/data/centres/CENTRE/runs/REHEARSAL_ID/target/database.sqlite`.

The generic `compare` command compares physical table names and is not a migration
approval check: without same-schema projection files it will report `BLOCKED` for a
legacy source and a v2 target. Do not use that result as evidence of migration
failure or success.

An authorised process must produce and seal a final run before evidence
transfer. The sealed `REHEARSAL_ID` directory is not that run and must not be
passed to `export`, `import` or `publish-check`. Use a distinct
`SEALED_RUN_ID` produced by that authorised process. The current CLI has no
operator sealing command.

For an authorised sealed run without `retired-archive.zip`, create the export:

```sh
install -d -m 0700 /data/centres/CENTRE/protected-bundles
umask 077
uv run python -m app.legacy_migration export \
  --run-path /data/centres/CENTRE/runs/SEALED_RUN_ID \
  --output /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip
```

If the sealed run contains `retired-archive.zip`, do not run the previous
command. Use the same passphrase file supplied to the authorised process:

```sh
install -d -m 0700 /data/centres/CENTRE/protected-bundles
umask 077
uv run python -m app.legacy_migration export \
  --run-path /data/centres/CENTRE/runs/SEALED_RUN_ID \
  --output /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip \
  --passphrase-file /etc/sims/migration-passphrase
```

In both cases, `export` writes the ZIP as mode `0400`; do not make the sealed
bundle writable. Create a read-only checksum before transfer:

```sh
sha256sum /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip \
  > /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip.sha256
chmod 0400 /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip.sha256
```

The passphrase option verifies the nested AES-256 retired archive; it does not
encrypt the outer export ZIP. Transfer the ZIP and checksum only through the
approved encrypted channel. Never send the passphrase with the ZIP or include
it in a bundle. Record the sender, receiver, checksum and retention expiry.

On the receiving host, import a sealed run without a retired archive as follows:

```sh
uv run python -m app.legacy_migration import \
  --bundle /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip \
  --run-path /data/centres/CENTRE/imported/SEALED_RUN_ID
```

When the transferred sealed run contains `retired-archive.zip`, include the
same protected passphrase file:

```sh
uv run python -m app.legacy_migration import \
  --bundle /data/centres/CENTRE/protected-bundles/SEALED_RUN_ID.zip \
  --run-path /data/centres/CENTRE/imported/SEALED_RUN_ID \
  --passphrase-file /etc/sims/migration-passphrase
```

`import` creates sealed evidence with mode `0500` on the run and directories
and `0400` on files. Do not chmod the imported run to `0700` or `0600`: that
would make evidence mutable and can make `publish-check` fail. If a working
copy is needed, create it separately, mark it non-publishable, and retain the
sealed run unchanged. After the receiving owner records the receipt, source
and destination custodians, retention expiry and checksum, remove temporary
transfer copies under the centre's approved media-disposal procedure.

## Approval and publication boundary

`rehearse` always invokes the runner with `publish=False`. Its candidate manifest
therefore contains the fingerprint `rehearsal-no-publication`, and that candidate
cannot pass `publish-check`. The rehearsal target is evidence only. An
exported/imported sealed final run is also evidence until an authorised process
publishes its database; neither is a deployment database.

`publish-check` applies only to a sealed run produced by an authorised process
that invokes the runner with `publish=True`, and requires a fresh destination path
plus the matching 64-character lower-case destination QR fingerprint:

```sh
PUBLISHED_RUN=/data/centres/CENTRE/published-runs/PUBLISHED_RUN_ID
ARCHIVE="$PUBLISHED_RUN/retired-archive.zip"
if test -e "$ARCHIVE" || test -L "$ARCHIVE"; then
  test -f "$ARCHIVE" && test ! -L "$ARCHIVE"
  uv run python -m app.legacy_migration publish-check \
    --run "$PUBLISHED_RUN" \
    --approve CANDIDATE_DIGEST \
    --destination-db /data/centres/CENTRE/published/RELEASE_ID/database.sqlite \
    --receipt /data/centres/CENTRE/receipts/RELEASE_ID.publish-receipt.json \
    --qr-key-fingerprint DESTINATION_QR_DIGEST_KEY_FINGERPRINT \
    --passphrase-file /etc/sims/migration-passphrase
else
  uv run python -m app.legacy_migration publish-check \
    --run "$PUBLISHED_RUN" \
    --approve CANDIDATE_DIGEST \
    --destination-db /data/centres/CENTRE/published/RELEASE_ID/database.sqlite \
    --receipt /data/centres/CENTRE/receipts/RELEASE_ID.publish-receipt.json \
    --qr-key-fingerprint DESTINATION_QR_DIGEST_KEY_FINGERPRINT
fi
```

Include `--passphrase-file` when the publication run contains
`retired-archive.zip`; otherwise omit that option. Use the same protected
passphrase file supplied to `rehearse`, with mode `0600`, and keep it in a
separate custody channel from the run and its export. The check verifies the
retired archive; it does not publish or encrypt the run.


The current CLI has no operator command to invoke `publish=True`; do not invent
one or treat the command above as runnable after `rehearse`. An authorised
migration process must produce the publication run, destination database and
media, then provide runtime evidence and the matching fingerprint. Until it does,

Operational policy permits only an actual published current-schema destination
after the receipt and owner approval are recorded. `simsctl deploy` cannot enforce
that publication gate; preserve source and run evidence until the retention
decision is recorded.

## 9. Backup, off-VM copy and restore

The backup profile currently requires these exact paths:

```text
SIMS_DATA_DIR=/var/lib/sims
SIMS_BACKUP_DIR=/var/backups/sims
SIMS_BACKUP_PASSPHRASE_FILE=/etc/sims/backup-passphrase
```

A backup checkpoints the current SQLite database, checks the current schema, copies
the database, media, retained evidence and application secret into a temporary
restricted tree, writes a manifest with size and SHA-256 values, encrypts one
`payload.tar` in an AES-encrypted ZIP and verifies the archive before retaining it.
Temporary plaintext is removed by the backup implementation. The archive is still
sensitive: it contains the application secret and customer data.

Migration runs under `/data/centres/...` are not included automatically. Before
`simsctl backup`, copy each sealed run into the configured retained-evidence tree,
then register its digest, owner and retention decision:

```sh
CENTRE=centre-id
RUN_ID=SEALED_RUN_ID
RUN_PATH="/data/centres/${CENTRE}/runs/${RUN_ID}"
EVIDENCE_PARENT="/var/lib/sims/retained-migration-evidence/${CENTRE}"
EVIDENCE_PATH="${EVIDENCE_PARENT}/${RUN_ID}"
DIGEST_FILE="${EVIDENCE_PATH}/evidence.sha256"
DIGEST_TEMP="${EVIDENCE_PARENT}/.${RUN_ID}.evidence.sha256"
if test -e "$DIGEST_FILE" || test -L "$DIGEST_FILE" ||
   test -e "$DIGEST_TEMP" || test -L "$DIGEST_TEMP"; then
  echo "refusing to overwrite existing evidence digest: $DIGEST_FILE" >&2
  exit 1
fi
install -d -o 10001 -g 10001 -m 0700 "$EVIDENCE_PARENT"
if test -e "$EVIDENCE_PATH" || test -L "$EVIDENCE_PATH"; then
  echo "refusing to merge into existing evidence path: $EVIDENCE_PATH" >&2
  exit 1
fi
mkdir -m 0500 -- "$EVIDENCE_PATH"
cp -a --no-preserve=ownership "$RUN_PATH"/. "$EVIDENCE_PATH"/
chown -R 10001:10001 "$EVIDENCE_PATH"
find "$EVIDENCE_PATH" -type d -exec chmod 500 {} +
find "$EVIDENCE_PATH" -type f -exec chmod 400 {} +
find "$EVIDENCE_PATH" -type f -print0 | sort -z | xargs -0 sha256sum \
  > "$DIGEST_TEMP"
chmod 0400 "$DIGEST_TEMP"
chown 10001:10001 "$DIGEST_TEMP"
mv -- "$DIGEST_TEMP" "$DIGEST_FILE"
```

The digest is inside the retained run so `simsctl prune_runs` continues to see
only supported run directories under `/var/lib/sims/runs`; do not place this
digest directly under that pruned directory.

If the copy or digest command fails, treat the destination as a partial run and
do not rerun into it. Remove it only after an explicit integrity check and
owner approval, then repeat the procedure with a new run ID.

The centre evidence register must record the source run, copied path, digest-file
digest, centre owner, approval, retention expiry and the backup archive that
contains it. Verify the copy before continuing. The encrypted backup then includes
the retained evidence; the source run remains outside the deployment tree until
the approved retention handoff is complete.

### Approved-operator, TOTP and audit gate

`simsctl` does not implement an approved-operator or TOTP step-up gate. Before
each backup, restore, image upgrade, rollback or off-VM transfer, a named
approved operator must complete the centre's external TOTP step-up and obtain
the required owner approval. Record the audit event ID, operator, approver,
UTC time, command, archive and image/schema revisions. Do not record tokens,
passphrases or customer data. If the external gate or audit record is not
available, hold the operation.

The shipped systemd backup unit is unattended and has no TOTP or approval
integration. Do not enable `sims-backup.timer` for production until an approved
external gate wraps the operation and its audit evidence is tested. Runtime
evidence for that gate is not available in this worktree.

After the external approval and TOTP audit gate succeeds, run an on-host backup
and verify a named archive:

```sh
simsctl backup
ls -1 /var/backups/sims/sims-backup-*.zip
simsctl backup verify sims-backup-YYYYMMDDTHHMMSSZ-32HEX.zip
```

Use the systemd units for the scheduled server profile:

```sh
cd /opt/sims
install -m 0644 deploy/systemd/sims-backup.service /etc/systemd/system/
install -m 0644 deploy/systemd/sims-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl disable --now sims-backup.timer
systemctl status sims-backup.timer
```

Keep the timer disabled until the external gate is implemented and tested. After
the centre owner approves enabling it, the timer runs at 02:15 with a 15-minute
random delay and is persistent. Record service output, archive name, image/app/
schema revisions, manifest digest and verification result. The implementation
limits archive bytes/files and applies `SIMS_BACKUP_RETENTION_COUNT`; it does not
make an off-VM copy.

Copy only the encrypted ZIP to an approved off-VM destination. Transfer the
passphrase through a separate approved channel and keep it under a named custodian.
Record centre, backup time, schema/app/image revision, archive size, SHA-256,
recipient, receipt, retention and the next restore date. Never copy
`database.sqlite`, media, extracted payloads or the passphrase together. A missing
receipt or failed digest is a failed transfer; do not call an older archive current.

After the external approval and TOTP audit gate succeeds, stop writers and
confirm the archive name, off-VM receipt and passphrase custody. Then run:

```sh
simsctl restore sims-backup-YYYYMMDDTHHMMSSZ-32HEX.zip
```

`restore` verifies the encrypted archive, expected image and current schema before
atomically staging and promoting database, media, retained evidence and the
application secret. It health-checks the backend and restores the previous state if
promotion or health fails. If the operation journal reports an interrupted restore
or backup, re-run `simsctl status` and the same command only after the journal
recovery message is understood; do not delete journal or rollback files by hand.

## 10. Upgrade and rollback

For an application image upgrade:

1. Record current `simsctl status`, the running backend image digest, app revision
   and the current configured image name.
2. Run `simsctl backup` and `simsctl backup verify ARCHIVE` while the current image
   is still configured. The archive manifest records that image digest and restore
   verification requires the configured image to match it.
3. Change `SIMS_BACKEND_IMAGE` to a new versioned image name in `.env`, then build
   the new pinned images with `simsctl build` while connected to the approved build
   sources. Do not rebuild over the image name recorded by the backup.
4. Re-run `simsctl doctor` and capture the result.
5. Recreate frontend and backend with the Compose command in section 5.
6. Test the canonical HTTPS `/` route, login, a representative read and one
   approved write from a LAN client.
7. Keep both image names/digests and the verified archive until the acceptance owner
   signs the result.

The current operator target is schema revision `0127_restricted_auth_sessions`.
Compose service startup does not run Alembic. `simsctl deploy` validates that the
selected input is already at the target revision; it is not a general schema
upgrade path.
A future schema revision needs its own reviewed migration and evidence before this
runbook can be changed.

If deployment promotion fails, allow `simsctl` to complete its built-in rollback
and read the operation journal. For an image rollback after an upgrade:

1. Edit `.env` so all image names point to the recorded prior configuration.
2. Confirm the prior backend image is present and has the recorded digest:
   `docker image inspect --format '{{.Id}}' PRIOR_BACKEND_IMAGE`.
3. Run `simsctl restore ARCHIVE` only after that digest/configuration is restored;
   restore verifies the archive against the configured backend image before it
   changes data.
4. Recreate frontend and backend with the recorded prior image configuration, then
   repeat the client checks. If restore or health checks fail, keep the service
   stopped, preserve the archive, journal and redacted logs, and escalate as an
   incident.

To stop the stack deliberately:

```sh
simsctl down
```

## 11. Incident handling

Treat any of these as an incident: an unexpected listener or IPv6 endpoint, a
canonical or mDNS address mismatch, a certificate or redirect failure, a failed
backup verification, an unknown journal phase, a blocked migration report, a
checksum mismatch, a source/destination path overlap, an exposed token or a
restore health failure.

1. Stop publication and further migration/deployment actions.
2. If data integrity is uncertain, stop backend writers and keep the last known
   good archive and rollback snapshot.
3. Do not edit SQLite files, operation journals, Caddy volumes or firewall chains by
   hand.
4. Capture timestamps, command names, exit status, image/schema revisions,
   `simsctl status`, relevant redacted `simsctl logs` output, archive and receipt
   digests, and the client test matrix. Do not capture customer rows, URLs with
   tokens, secrets or passphrases.
5. Classify the exposed credential and contain it through its owning system:
   - QR/card credential: revoke or invalidate the affected credential and stop
     issuing it; reprint or map the card only after owner approval.
   - Session or application secret: revoke active sessions, rotate the secret
     under the approved secret procedure and plan reauthentication; old
     secret-derived signatures and credentials no longer validate.
   - Cloudflare API token: revoke it through the DNS owner, issue a least-
     privilege replacement, update `.env` with mode `0600` and re-run ingress
     checks.
6. Keep publication and service access closed until containment completes. Record
   the credential type, audit event, owner, UTC time and resulting revocation or
   rotation without recording the token value.
7. Restore only from a verified archive after owner approval. Re-run health,
   certificate, redirect, mDNS and LAN client tests before reopening service.

### Lost-secret recovery

- If the backup passphrase is lost, mark every archive that needs it as
  unverifiable. The custodian and centre owner must approve either recovery of the
  original passphrase or retirement of those archives. If it cannot be recovered,
  approve a recorded rotation before generating a new passphrase. Record the old
  archive impact and custody decision, preserve the old passphrase for archives
  that remain recoverable, and do not overwrite the existing target. Old encrypted
  archives cannot be restored with the new passphrase; record that data-loss risk
  and do not call them recoverable.

```sh
set -eu
umask 077
temporary=$(mktemp /etc/sims/.backup-passphrase.XXXXXX)
cleanup() { rm -f -- "$temporary"; }
trap cleanup EXIT HUP INT TERM
openssl rand -hex 32 >"$temporary"
value=$(tr -d '\n' <"$temporary")
test "${#value}" -eq 64
case "$value" in
  ''|*[!0123456789abcdef]*) exit 1 ;;
esac
test "$(wc -c <"$temporary")" -eq 65
chown 10001:10001 "$temporary"
chmod 0600 "$temporary"
test "$(stat -c '%u:%g %a' "$temporary")" = "10001:10001 600"
target=/etc/sims/backup-passphrase
if test -e "$target" || test -L "$target"; then
  echo "refusing to overwrite existing backup passphrase: $target" >&2
  exit 1
fi
mv -- "$temporary" "$target"
trap - EXIT HUP INT TERM
```
- If `SIMS_SECRET_KEY` is exposed or lost, stop service and obtain Security and
  centre-owner approval. Prefer restoring the application secret from a verified
  archive after restoring its matching image/configuration. Without such an
  archive, generate a new production secret, update `.env` with mode `0600`, and
  plan reauthentication and QR/card credential consequences: signatures and
  secret-derived credentials made with the old value will no longer validate.
  Create and verify a new encrypted backup.
- `.env` is not fully reconstructed by a backup: the archive restores the
  application secret value, not host paths, DNS, image names or Cloudflare
  credentials. Reconstruct those values from `deploy/.env.example`, the approved
  deployment register and the named network/DNS owner. Never reuse
  `replace-me` values. Rotate any Cloudflare token that may have been exposed,
  and record which old archives are unusable after a passphrase or secret change.

## 12. Operator acceptance record

Acceptance is based on runtime evidence from the actual Debian host and LAN
clients. Unit tests, Compose parsing and a macOS host check do not prove this
record. The following remain unchecked until an operator captures evidence:

- [ ] Media/database transaction evidence shows every Compose container had
      `restart=no` before the transaction and after each recreate; services were
      started only after the `database-promoted` marker and digest match, then
      `unless-stopped` was re-applied after `active`. If this guard cannot be
      evidenced, acceptance is blocked.
- [ ] Database promotion has a no-start control or independently verified runtime
      guard. The current transient backend health start is a blocker; do not
      mark acceptance complete until this condition is cleared.
- [ ] Debian host package and Docker/Compose versions recorded.
- [ ] `simsctl status` and host checks that do not depend on Avahi IPC are
      recorded. The expected `simsctl doctor` mDNS failure with the host daemon
      disabled is recorded as a limitation, not a pass.
- [ ] `simsctl firewall install` rules are saved and reviewed; no IPv6 web listener
      or public route exists.
- [ ] Sanitised Compose starts `legacy-mdns` and its `avahi-daemon` healthcheck
      reports healthy; independent macOS, iOS, Windows and Android LAN-client
      `.local` lookups resolve to `SIMS_EXPECTED_LAN_IP`.
- [ ] PfSense host override resolves the canonical hostname to the LAN IPv4 address.
- [ ] Staging DNS-01 certificate, production DNS-01 certificate and renewal failure
      behaviour are tested with separate Caddy storage volumes.
- [ ] Legacy HTTP card URL redirects without token logging or profile exposure on
      supported browsers and scanners.
- [ ] Fresh start, image upgrade, encrypted backup, off-VM receipt, verification,
      restore and rollback are rehearsed.
- [ ] Migration rehearsal, comparison, owner approval and publish receipt exist for
      each centre; only the approved current-schema destination is selected.
- [ ] The durable media phase records `services-stopped` after the exact
      all-service stop check and before backup; after backup verification, the
      stopped state and `restart=no` policies are reasserted and the marker is
      written again before any media rename or database promotion.
- [ ] `media_manifest_sha256` matches the published `media-manifest.jsonl`, and
      `media_sha256`/`media_file_count` match the published, staged and current
      media trees; the phase marker records database/media release match.
- [ ] Media promotion and any rollback result are recorded, including failure
      phase or recovery evidence; rollback media remains until owner acceptance.
- [ ] Post-activation LAN media smoke evidence proves representative upload,
      read-back and application health with the promoted database release.

Record evidence outside Git in the centre's approved evidence store. Do not add
customer data, raw databases, passphrases, tokens or extracted backup payloads to
this repository.
