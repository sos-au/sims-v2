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

Use a dedicated Debian host with a local filesystem for the data tree. The
controller rejects NFS, CIFS, SMB3, filesystem types matching `fuse.*`, and
SSHFS; its match does not include `fuseblk`. The deployment preflight below
rejects filesystem types beginning with `fuse`, including `fuse.*` and `fuseblk`,
before the transaction. Keep the repository at `/opt/sims` in the examples below.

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
SIMS_BACKUP_PASSPHRASE_FILE=/etc/sims/backup-passphrase
test ! -L "$SIMS_BACKUP_PASSPHRASE_FILE"
simsctl init
```
`init` copies `deploy/.env.example`, creates a random application secret, creates
the random backup passphrase at the configured absolute path and applies mode
`0600`. The explicit preflight above rejects an existing passphrase symlink,
including a dangling symlink, before `init` runs. If a regular passphrase file
already exists, retain exactly mode `0600`. Keep `.env` and the passphrase under
separate access controls. Never paste either value into a ticket, shell transcript
or chat.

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
- `SIMS_MIN_FREE_BYTES` to an explicit numeric free-space floor before any
  command that loads configuration. The shipped example uses `10737418240`
  (10 GiB); replace it with the approved value after measuring the data and
  backup filesystems. This floor is required for staging and rollback headroom,
  not an optional tuning value.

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

On the Debian host, build the pinned images and install the firewall before the
handoff. Do not start `legacy-mdns` or poll its healthcheck in this pre-handoff
stage; activation starts it only after `database-promoted` and the digest
checks.

```sh
set -eu
cd /opt/sims
simsctl build
simsctl firewall install
```

The pinned host-network `legacy-mdns` container runs `avahi-daemon` and owns UDP
5353. The image does not include `avahi-resolve-host-name`, so no container-side
resolver command is provided. The post-handoff activation sequence starts the
container and polls its healthcheck while `restart=no`; `simsctl mdns start`
then uses the host Avahi IPC socket and is not usable while the host daemon is
disabled. Acceptance must use the actual per-client mDNS and browser tests below.
Do not run the client checks below during pre-handoff preparation. Run them only
after `database-promoted`, all four service healthchecks are healthy and
`restart=no`; repeat them after production ingress bootstrap as part of the
activation evidence gate. Before that point, this section is limited to the
firewall, DNS authority and configuration checks above.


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

Create the frontend and backend containers without starting them. There is
intentionally no `up` subcommand in `simsctl`; do not start application services
until the selected current database handoff is complete:

```sh
set -eu
COMPOSE_PROJECT=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_COMPOSE_PROJECT=")))' deploy/.env)
test -n "$COMPOSE_PROJECT"
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --no-start --no-deps frontend backend
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
```

The command reads `SIMS_COMPOSE_PROJECT` from the validated `.env` without
evaluating shell code.
Prepare the Caddy settings only after DNS and the firewall are ready. Staging
uses separate Caddy data and config volumes from production and the Let's
Encrypt staging directory. Do not run `ingress bootstrap`, start Caddy or run a
TLS handshake in this pre-handoff section. Those operations are deferred until
the `database-promoted` activation sequence below.

Record the approved staging `SIMS_ACME_CA` and token custody, then record the
approved production `SIMS_ACME_CA` and token custody separately. Keep production
storage and configuration untouched while staging is tested. The renewal-failure
test is unavailable with the current repository tooling:
`simsctl ingress bootstrap staging` starts Caddy with the selected staging
volumes and waits for certificate readiness; it has no force-renew or
renew-on-demand control. An invalid token against an existing volume can pass
without an ACME attempt and is not renewal evidence. Keep this acceptance item
blocked.

When a reviewed force-renew control is available, the bounded staging-only test
must use a fresh isolated Compose project with separate `caddy_staging_data` and
`caddy_staging_config` volumes. Obtain a staging certificate with the approved
token, invoke force-renew with a controlled invalid DNS-01 token and a
90-second timeout, expect failure, prove the existing staging certificate
remains retained, and record only exit status, issuer/serial/fingerprint and
redacted error classification. Restore the approved token and configuration,
complete staging bootstrap successfully, prove the staging handshake and issuer,
run the all-service restart guard after each bootstrap/recreate and remove the
isolated test project. Never place tokens or token-bearing logs in evidence.
Until implemented and evidenced, production certificate acceptance remains
blocked.

The post-handoff activation sequence runs staging bootstrap and its issuer,
canonical HTTPS and redirect checks first, stops Caddy, changes to production
storage and CA, then runs production bootstrap and its trusted handshake. It
re-applies and asserts `restart=no` after each bootstrap/recreate before any
service is active. If any guard fails, keep activation blocked.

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
4. Before bridge retirement, the owner must approve credential retirement or
   revocation for every active legacy token and record the retirement map without
   raw token values. This repository has no safe operator command for token
   revocation, so retirement remains blocked until the external credential owner
   completes and evidences that step. Do not apply a legacy 404 while any active
   token remains usable at canonical HTTPS.
5. After credential retirement is evidenced, apply a reviewed Caddy configuration
   change that makes the legacy host return a safe 404 before any frontend or
   backend route. Keep the canonical HTTPS route unchanged. From macOS, iOS,
   Windows and Android clients, verify one retired legacy URL and one malformed
   legacy URL return 404, then verify the old token is rejected at the canonical
   HTTPS check-in route. Record DNS, mDNS, status, token-free evidence and the
   deployed Caddy configuration digest.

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

The CLI `publish-check` receipt at
`/data/centres/CENTRE/receipts/RELEASE_ID.publish-receipt.json` must be a
successful, read-only receipt for this candidate. It is evidence of the checks
the CLI can perform, but it does not bind the release destination or media
handoff. Before staging, the authorised publication owner must create
`/data/centres/CENTRE/receipts/RELEASE_ID.publication-approval.json` as a
separate, read-only approval record. It must contain `status: "SUCCESS"`,
`release_id`, `candidate_digest`, `destination_db`, `destination_media`,
`database_sha256`, `media_digest`, `media_file_count` and
`qr_digest_key_fingerprint`; the values must match the sealed candidate and the
paths and digests below. Do not include secrets, tokens or customer data.

The publication and media-handoff shell blocks below form one executable
script. Concatenate them in document order and run the result in one root
`bash` process; do not paste an individual fence into a new shell. Variables and
functions intentionally persist only within that single process, and every
failure exits before the next block.

```sh
set -eu
RELEASE_ID=RELEASE_ID
case "$RELEASE_ID" in
  ""|RELEASE_ID|*[!A-Za-z0-9_-]*) echo "use a fresh release ID" >&2; exit 1 ;;
esac
PUBLISHED_RUN="/data/centres/CENTRE/published-runs/PUBLISHED_RUN_ID"
PUBLISHED_DB="/data/centres/CENTRE/published/${RELEASE_ID}/database.sqlite"
PUBLISHED_MEDIA="/data/centres/CENTRE/published/${RELEASE_ID}/media"
CANDIDATE_MANIFEST="$PUBLISHED_RUN/candidate-manifest.json"
MEDIA_MANIFEST="$PUBLISHED_RUN/media-manifest.jsonl"
test -f "$CANDIDATE_MANIFEST" && test ! -L "$CANDIDATE_MANIFEST"
python3 - "$CANDIDATE_MANIFEST" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
manifest = json.loads(path.read_text(encoding="utf-8"))
if manifest.get("format") != "legacy-candidate-v2":
    raise SystemExit("candidate manifest format is invalid")
candidate_digest = manifest.get("candidate_digest")
payload = dict(manifest)
payload.pop("candidate_digest", None)
recomputed = hashlib.sha256(
    json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
if not isinstance(candidate_digest, str) or candidate_digest != recomputed:
    raise SystemExit("candidate manifest self-digest is invalid")
artefacts = manifest.get("artefacts")
database = manifest.get("database")
database_digest = manifest.get("database_sha256")
media_manifest_digest = manifest.get("media_manifest_sha256")
media_digest = manifest.get("media_sha256")
media_count = manifest.get("media_file_count")
fingerprint = manifest.get("qr_digest_key_fingerprint")
if (
    not isinstance(artefacts, dict)
    or not isinstance(database, str)
    or Path(database).name != database
    or not isinstance(media_count, int)
    or media_count < 0
    or not isinstance(fingerprint, str)
    or len(fingerprint) != 64
    or any(character not in "0123456789abcdef" for character in fingerprint)
):
    raise SystemExit("candidate manifest fields are invalid")
for digest in (database_digest, media_manifest_digest, media_digest):
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise SystemExit("candidate manifest digest field is invalid")
database_artefact = artefacts.get(f"target/{database}")
media_manifest_artefact = artefacts.get("media-manifest.jsonl")
if (
    not isinstance(database_artefact, dict)
    or database_artefact.get("sha256") != database_digest
    or not isinstance(media_manifest_artefact, dict)
    or media_manifest_artefact.get("sha256") != media_manifest_digest
):
    raise SystemExit("candidate manifest artefact bindings are invalid")
PY
test -f "$PUBLISHED_DB"
test -d "$PUBLISHED_MEDIA"
test ! -L "$PUBLISHED_MEDIA"
CANDIDATE_MANIFEST_DIGEST=$(sha256sum "$CANDIDATE_MANIFEST" | cut -d" " -f1)
EXPECTED_MEDIA_MANIFEST_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["media_manifest_sha256"])' "$CANDIDATE_MANIFEST")
test -f "$MEDIA_MANIFEST"
ACTUAL_MEDIA_MANIFEST_DIGEST=$(sha256sum "$MEDIA_MANIFEST" | cut -d" " -f1)
test "$ACTUAL_MEDIA_MANIFEST_DIGEST" = "$EXPECTED_MEDIA_MANIFEST_DIGEST"
EXPECTED_DB_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["database_sha256"])' "$CANDIDATE_MANIFEST")
ACTUAL_DB_DIGEST=$(sha256sum "$PUBLISHED_DB" | cut -d" " -f1)
test "$ACTUAL_DB_DIGEST" = "$EXPECTED_DB_DIGEST"
CANDIDATE_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["candidate_digest"])' "$CANDIDATE_MANIFEST")
EXPECTED_QR_DIGEST_KEY_FINGERPRINT=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["qr_digest_key_fingerprint"])' "$CANDIDATE_MANIFEST")
EXPECTED_MEDIA_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["media_sha256"])' "$CANDIDATE_MANIFEST")
EXPECTED_MEDIA_COUNT=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["media_file_count"])' "$CANDIDATE_MANIFEST")
PUBLISH_CHECK_RECEIPT="/data/centres/CENTRE/receipts/${RELEASE_ID}.publish-receipt.json"
test -f "$PUBLISH_CHECK_RECEIPT" && test ! -L "$PUBLISH_CHECK_RECEIPT"
test "$(stat -c '%a' "$PUBLISH_CHECK_RECEIPT")" = "400"
python3 - "$PUBLISH_CHECK_RECEIPT" "$CANDIDATE_DIGEST" <<'PY'
import json
import sys

receipt = json.load(open(sys.argv[1], encoding="utf-8"))
checks = receipt.get("checks")
if (
    receipt.get("format") != "legacy-publish-receipt-v1"
    or receipt.get("status") != "SUCCESS"
    or receipt.get("candidate_digest") != sys.argv[2]
    or not isinstance(checks, dict)
    or not checks
    or not all(value is True for value in checks.values())
):
    raise SystemExit("publish-check receipt is not a successful match for the candidate")
PY
PUBLISH_RECEIPT="/data/centres/CENTRE/receipts/${RELEASE_ID}.publication-approval.json"
test -f "$PUBLISH_RECEIPT" && test ! -L "$PUBLISH_RECEIPT"
test "$(stat -c '%a' "$PUBLISH_RECEIPT")" = "400"
python3 - "$PUBLISH_RECEIPT" "$RELEASE_ID" "$CANDIDATE_DIGEST" \
  "$PUBLISHED_DB" "$PUBLISHED_MEDIA" "$EXPECTED_DB_DIGEST" \
  "$EXPECTED_MEDIA_DIGEST" "$EXPECTED_MEDIA_COUNT" \
  "$EXPECTED_QR_DIGEST_KEY_FINGERPRINT" <<'PY'
import json
import sys

receipt = json.load(open(sys.argv[1], encoding="utf-8"))
release_id, candidate_digest, database, media, database_digest, media_digest, media_count, fingerprint = sys.argv[2:]
expected = {
    "status": "SUCCESS",
    "release_id": release_id,
    "candidate_digest": candidate_digest,
    "destination_db": database,
    "destination_media": media,
    "database_sha256": database_digest,
    "media_digest": media_digest,
    "media_file_count": int(media_count),
    "qr_digest_key_fingerprint": fingerprint,
}
if any(receipt.get(key) != value for key, value in expected.items()):
    raise SystemExit("publication approval receipt does not match the sealed release")
PY
DB_DIGEST_EVIDENCE="/data/centres/CENTRE/receipts/${RELEASE_ID}.database-sha256"
test ! -e "$DB_DIGEST_EVIDENCE" && test ! -L "$DB_DIGEST_EVIDENCE"
printf '%s  %s\n' "$ACTUAL_DB_DIGEST" "$PUBLISHED_DB" > "$DB_DIGEST_EVIDENCE"
chmod 0400 "$DB_DIGEST_EVIDENCE"
```

Verify that the published media manifest and media tree match the sealed
candidate manifest before stopping the service. `media_manifest_sha256` covers
`media-manifest.jsonl`; `media_sha256` and `media_file_count` are the candidate
tree digest and file count emitted by the migration runner. Verify each listed
media artefact and apply the runner's `_media_tree_digest` contract, then
compare the resulting digest and count with those candidate fields:

```sh
python3 - "$CANDIDATE_MANIFEST" "$PUBLISHED_MEDIA" "$MEDIA_MANIFEST" "${EXPECTED_MEDIA_DIGEST:-}" "${EXPECTED_MEDIA_COUNT:-}" <<'PY'
import hashlib
import json
import sys
from pathlib import Path, PurePosixPath

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
root = Path(sys.argv[2])
expected_marker_digest = sys.argv[4] or None
expected_marker_count = sys.argv[5]
media_manifest = Path(sys.argv[3])
expected_manifest_digest = manifest.get("media_manifest_sha256")
candidate_tree_digest = manifest.get("media_sha256")
candidate_tree_count = manifest.get("media_file_count")
if (
    not isinstance(expected_manifest_digest, str)
    or not isinstance(candidate_tree_digest, str)
    or not isinstance(candidate_tree_count, int)
    or candidate_tree_count < 0
):
    raise SystemExit("candidate manifest media fields are invalid")
if not media_manifest.is_file() or media_manifest.is_symlink():
    raise SystemExit("published media manifest is unsafe")
manifest_hash = hashlib.sha256()
with media_manifest.open("rb") as stream:
    for chunk in iter(lambda: stream.read(1_048_576), b""):
        manifest_hash.update(chunk)
if manifest_hash.hexdigest() != expected_manifest_digest:
    raise SystemExit("published media manifest does not match candidate")

artefacts = manifest.get("artefacts")
if not isinstance(artefacts, dict):
    raise SystemExit("candidate manifest has no artefacts")
expected_files = {}
for name, info in artefacts.items():
    if not isinstance(name, str) or not name.startswith("target/media/"):
        continue
    relative = name.removeprefix("target/media/")
    parts = PurePosixPath(relative).parts
    if not relative or any(part in {"", ".", ".."} for part in parts):
        raise SystemExit("candidate media artefact path is unsafe")
    if not isinstance(info, dict):
        raise SystemExit("candidate media artefact metadata is invalid")
    file_digest = info.get("sha256")
    file_size = info.get("size")
    if (
        not isinstance(file_digest, str)
        or len(file_digest) != 64
        or any(character not in "0123456789abcdef" for character in file_digest)
        or not isinstance(file_size, int)
        or file_size < 0
    ):
        raise SystemExit("candidate media artefact metadata is invalid")
    if relative in expected_files:
        raise SystemExit("candidate media artefact is duplicated")
    expected_files[relative] = (file_digest, file_size)

if not root.is_dir() or root.is_symlink():
    raise SystemExit("published media root is unsafe")
actual_files = {}
for item in sorted(root.rglob("*")):
    if item.is_symlink():
        raise SystemExit(f"media symlink: {item}")
    if item.is_dir():
        continue
    if not item.is_file():
        raise SystemExit(f"media member is not a regular file: {item}")
    relative = item.relative_to(root).as_posix()
    file_digest = hashlib.sha256()
    with item.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1_048_576), b""):
            file_digest.update(chunk)
    actual_files[relative] = (file_digest.hexdigest(), item.stat().st_size)
if actual_files != expected_files:
    raise SystemExit("published media does not match candidate artefacts")

def tree_digest(files):
    digest = hashlib.sha256()
    for relative, (file_digest, _) in sorted(files.items()):
        relative_bytes = relative.encode()
        digest.update(len(relative_bytes).to_bytes(8, "big"))
        digest.update(relative_bytes)
        digest.update(bytes.fromhex(file_digest))
    return digest.hexdigest(), len(files)

actual_tree = tree_digest(actual_files)
if actual_tree != tree_digest(expected_files):
    raise SystemExit("published media tree digest does not match candidate artefacts")
if actual_tree != (candidate_tree_digest, candidate_tree_count):
    raise SystemExit("published media tree does not match candidate fields")
if expected_marker_digest is not None:
    try:
        marker_count = int(expected_marker_count)
    except ValueError as error:
        raise SystemExit("media marker tree count is invalid") from error
    if actual_tree != (expected_marker_digest, marker_count):
        raise SystemExit("published media tree does not match media marker")
PY
```

The current runtime does not hold `/run/lock/simsctl.lock` across the direct
media renames, marker writes and nested `simsctl` calls. Do not execute the media
handoff below: acceptance is blocked until one controller operation owns that
lock across every database, media, archive and marker change. A shell wrapper
cannot provide inherited lock ownership safely.

```sh
SIMS_DATA_DIR=/var/lib/sims
MEDIA_STAGE="${SIMS_DATA_DIR}/staging/media-${RELEASE_ID}"
CURRENT_DB="${SIMS_DATA_DIR}/current/database.sqlite"
CURRENT_MEDIA="${SIMS_DATA_DIR}/current/media"
ROLLBACK_MEDIA="${SIMS_DATA_DIR}/rollback/media-${RELEASE_ID}"
FAILED_MEDIA="${SIMS_DATA_DIR}/rollback/failed-media-${RELEASE_ID}"
set -eu
echo "BLOCKED: media handoff requires controller-owned serialisation" >&2
exit 1
COMPOSE_PROJECT=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_COMPOSE_PROJECT=([A-Za-z0-9_-]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
test -n "$COMPOSE_PROJECT"
SIMS_MIN_FREE_BYTES=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_MIN_FREE_BYTES=")))' deploy/.env)
test "$SIMS_MIN_FREE_BYTES" -ge 0
for path in "${SIMS_DATA_DIR}/current" "${SIMS_DATA_DIR}/staging" "${SIMS_DATA_DIR}/rollback"; do
  fs_type=$(findmnt -n -o FSTYPE -T "$path")
  case "$fs_type" in
    fuse*) echo "FUSE filesystem is not allowed for deployment paths: $path ($fs_type)" >&2; exit 1 ;;
  esac
done
test -f "$CURRENT_DB"
PREVIOUS_MEDIA_STATE=unknown
PREVIOUS_ARCHIVE_NAME=
PREVIOUS_DB_DIGEST=
PREVIOUS_MEDIA_DIGEST=
PREVIOUS_MEDIA_COUNT=0
EXPECTED_DB_DIGEST=${EXPECTED_DB_DIGEST:-}
EXPECTED_MEDIA_DIGEST=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["media_sha256"])' "$CANDIDATE_MANIFEST")
EXPECTED_MEDIA_COUNT=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["media_file_count"])' "$CANDIDATE_MANIFEST")
test "${#EXPECTED_MEDIA_DIGEST}" -eq 64
test "$EXPECTED_MEDIA_COUNT" -ge 0
CANDIDATE_MANIFEST_DIGEST=${CANDIDATE_MANIFEST_DIGEST:-}
MEDIA_PHASE="${SIMS_DATA_DIR}/operation/media-release-${RELEASE_ID}.json"
test ! -L "${SIMS_DATA_DIR}/operation"
install -d -m 0700 "${SIMS_DATA_DIR}/operation"
test ! -e "$MEDIA_PHASE" && test ! -L "$MEDIA_PHASE"
for existing_marker in "${SIMS_DATA_DIR}/operation"/media-release-*.json; do
  if test -e "$existing_marker" || test -L "$existing_marker"; then
    echo "existing media marker requires owner acceptance before a new release" >&2
    exit 1
  fi
done
test -n "$COMPOSE_PROJECT"
write_media_phase() {
  phase=$1
  python3 - "$MEDIA_PHASE" "$RELEASE_ID" "$phase" "$PUBLISHED_DB" "$PUBLISHED_MEDIA" "$PREVIOUS_MEDIA_STATE" "$PREVIOUS_ARCHIVE_NAME" "$PREVIOUS_DB_DIGEST" "$PREVIOUS_MEDIA_DIGEST" "$PREVIOUS_MEDIA_COUNT" "$CURRENT_DB" "$CURRENT_MEDIA" "$MEDIA_STAGE" "$ROLLBACK_MEDIA" "$FAILED_MEDIA" "$EXPECTED_DB_DIGEST" "$EXPECTED_MEDIA_DIGEST" "$EXPECTED_MEDIA_COUNT" "$CANDIDATE_MANIFEST" "$CANDIDATE_MANIFEST_DIGEST" "$CANDIDATE_DIGEST" "$MEDIA_MANIFEST" "$EXPECTED_MEDIA_MANIFEST_DIGEST" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
(
    release_id,
    phase,
    database,
    media,
    previous_media_state,
    previous_archive,
    previous_db_digest,
    previous_media_digest,
    previous_media_count,
    current_database,
    current_media,
    media_stage,
    rollback_media,
    failed_media,
    expected_db_digest,
    expected_media_digest,
    expected_media_count,
    candidate_manifest,
    candidate_manifest_digest,
    candidate_digest,
    media_manifest,
    media_manifest_digest,
) = sys.argv[2:]
payload = {
    "release_id": release_id,
    "phase": phase,
    "database": database,
    "media": media,
    "previous_media_state": previous_media_state,
    "previous_archive_name": previous_archive,
    "previous_db_digest": previous_db_digest,
    "previous_media_digest": previous_media_digest,
    "previous_media_count": int(previous_media_count),
    "current_database": current_database,
    "current_media": current_media,
    "media_stage": media_stage,
    "rollback_media": rollback_media,
    "failed_media": failed_media,
    "expected_db_digest": expected_db_digest,
    "expected_media_digest": expected_media_digest,
    "expected_media_count": expected_media_count,
    "candidate_manifest": candidate_manifest,
    "candidate_manifest_digest": candidate_manifest_digest,
    "candidate_digest": candidate_digest,
    "media_manifest": media_manifest,
    "media_manifest_digest": media_manifest_digest,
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
media_tree_digest() {
  python3 - "$1" <<'PY'
import hashlib
import sys
from pathlib import Path

root = Path(sys.argv[1])
if not root.is_dir() or root.is_symlink():
    raise SystemExit("media root is unsafe")
digest = hashlib.sha256()
count = 0
for item in sorted(root.rglob("*")):
    if item.is_symlink():
        raise SystemExit("media tree contains a symlink")
    if item.is_dir():
        continue
    if not item.is_file():
        raise SystemExit("media tree contains a non-file")
    relative = item.relative_to(root).as_posix().encode()
    file_digest = hashlib.sha256()
    with item.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1_048_576), b""):
            file_digest.update(chunk)
    digest.update(len(relative).to_bytes(8, "big"))
    digest.update(relative)
    digest.update(file_digest)
    count += 1
print(f"{digest.hexdigest()}|{count}")
PY
}
disable_restarts() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  if test -n "$containers"; then
    env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
      /usr/bin/docker update --restart=no $containers
  fi
}
enable_restarts() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  if test -n "$containers"; then
    env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
      /usr/bin/docker update --restart=unless-stopped $containers
  fi
}
assert_restarts_disabled() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  for container in $containers; do
    test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
  done
}
assert_restarts_enabled() {
  containers=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --all -q)
  for container in $containers; do
    test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = unless-stopped
  done
}
test ! -e "$MEDIA_STAGE" && test ! -L "$MEDIA_STAGE"
test ! -e "$ROLLBACK_MEDIA" && test ! -L "$ROLLBACK_MEDIA"
test ! -e "$FAILED_MEDIA" && test ! -L "$FAILED_MEDIA"
BACKUP_TREE_BEFORE=$(python3 - /var/backups/sims <<'PY'
import sys
from pathlib import Path

root = Path(sys.argv[1])
total = files = 0
def add_file_tree(path):
    global total, files
    for child in path.rglob("*"):
        if child.is_symlink() or (not child.is_file() and not child.is_dir()):
            raise SystemExit("backup temporary entry is unsafe")
        if child.is_file():
            total += child.stat().st_size
            files += 1
for item in root.iterdir():
    if item.name == ".tmp":
        if item.is_symlink() or not item.is_dir():
            raise SystemExit("backup temporary directory is unsafe")
        entries = list(item.iterdir())
        if len(entries) > 1024:
            raise SystemExit("backup temporary directory is too large")
        for entry in entries:
            if not entry.name.startswith(("sims-server-", ".sims-server-")):
                raise SystemExit("backup temporary entry is unsafe")
            if entry.is_symlink() or not entry.is_dir():
                raise SystemExit("backup temporary entry is unsafe")
            add_file_tree(entry)
    elif item.is_symlink() or not item.is_file():
        raise SystemExit("backup tree contains an unsafe entry")
    else:
        total += item.stat().st_size
        files += 1
print(f"{total}|{files}")
PY
)
IFS='|' read -r BACKUP_BYTES_BEFORE BACKUP_FILES_BEFORE <<< "$BACKUP_TREE_BEFORE"
test "$BACKUP_BYTES_BEFORE" -ge 0
MEDIA_SOURCE_BYTES=$(du -sb "$PUBLISHED_MEDIA" | cut -f1)
test "$MEDIA_SOURCE_BYTES" -ge 0
MEDIA_STAGE_RESERVATION=$((MEDIA_SOURCE_BYTES * 2 + SIMS_MIN_FREE_BYTES))
DATA_FREE_BYTES=$(df -Pk "$SIMS_DATA_DIR" | awk 'NR==2 {print $4 * 1024}')
test "$DATA_FREE_BYTES" -ge "$MEDIA_STAGE_RESERVATION"
mkdir -m 0500 -- "$MEDIA_STAGE"
write_media_phase staged
if ! cp -a --no-preserve=ownership "$PUBLISHED_MEDIA"/. "$MEDIA_STAGE"/; then
  if rm -rf -- "$MEDIA_STAGE"; then
    echo "partial media stage cleaned; retain staged marker and stop before recovery" >&2
  else
    echo "partial media stage retained under the staged marker; preserve evidence" >&2
  fi
  exit 1
fi
```

Run the preceding exact manifest check again with `"$MEDIA_STAGE"` as its
second argument and the same candidate manifest and `media-manifest.jsonl` as
its first and third arguments. Do not continue unless both checks return
success. `CURRENT_MEDIA` intentionally still contains the old media at this
point; after `write_media_phase media-promoted`, repeat the check with
`"$CURRENT_MEDIA"` as the second argument before writing `database-promoted`.
Under the approved operator/TOTP gate, stop all services before creating a
verified pre-change backup. `simsctl backup` requires `current/media`; if it is
absent, create an empty service-owned directory first. The backup records
no-media as an empty media tree, not as an absent path.

`simsctl deploy` creates another backup and can run `prune_backup_overflow`
before applying `SIMS_BACKUP_RETENTION_COUNT`. Retention count alone does not
protect the exact rollback archive. Require configured backup capacity for two
archives, pin the verified `PREVIOUS_ARCHIVE_NAME` outside the prunable backup
tree, and re-check or restore that exact archive before any media rename. If
the capacity precondition fails, abort before the database transaction. Keep
the archive, pin and verification evidence until the owner accepts the
deployment. After acceptance, record the retention decision and remove only the
exact archive and pin under the approved retention procedure; never remove them
with a wildcard.

```sh
BACKUP_RETENTION_COUNT=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_BACKUP_RETENTION_COUNT=([0-9]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
case "$BACKUP_RETENTION_COUNT" in
  ''|*[!0-9]*) echo "SIMS_BACKUP_RETENTION_COUNT must be at least 2" >&2; exit 1 ;;
esac
test "$BACKUP_RETENTION_COUNT" -ge 2

if test -e "$CURRENT_MEDIA" || test -L "$CURRENT_MEDIA"; then
  test -d "$CURRENT_MEDIA" && test ! -L "$CURRENT_MEDIA"
  PREVIOUS_MEDIA_STATE=present
else
  install -d -o 10001 -g 10001 -m 0700 "$CURRENT_MEDIA"
  PREVIOUS_MEDIA_STATE=empty
fi
IFS='|' read -r PREVIOUS_MEDIA_DIGEST PREVIOUS_MEDIA_COUNT <<< "$(media_tree_digest "$CURRENT_MEDIA")"
test "${#PREVIOUS_MEDIA_DIGEST}" -eq 64
test "$PREVIOUS_MEDIA_COUNT" -ge 0
PREVIOUS_DB_DIGEST=$(sha256sum "$CURRENT_DB" | cut -d" " -f1)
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
BACKUP_MAX_BYTES=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_MAX_BACKUP_BYTES=([0-9]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
BACKUP_MAX_FILES=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_MAX_BACKUP_FILES=([0-9]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
PREVIOUS_ARCHIVE_BYTES=$(stat -c '%s' "$PREVIOUS_ARCHIVE")
case "$BACKUP_MAX_BYTES:$BACKUP_MAX_FILES" in
  ''|*[!0-9:]*|*:) echo "backup limits are not numeric" >&2; exit 1 ;;
esac
test "$BACKUP_MAX_FILES" -ge "$((BACKUP_FILES_BEFORE + 2))"
test "$BACKUP_MAX_BYTES" -ge "$((BACKUP_BYTES_BEFORE + PREVIOUS_ARCHIVE_BYTES * 2))"
PREVIOUS_ARCHIVE_PIN="${SIMS_DATA_DIR}/operation/${RELEASE_ID}-${PREVIOUS_ARCHIVE_NAME}.pin"
test ! -e "$PREVIOUS_ARCHIVE_PIN" && test ! -L "$PREVIOUS_ARCHIVE_PIN"
cp -- "$PREVIOUS_ARCHIVE" "$PREVIOUS_ARCHIVE_PIN"
chmod 0400 "$PREVIOUS_ARCHIVE_PIN"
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
CURRENT_DB="${SIMS_DATA_DIR}/current/database.sqlite"
test -f "$CURRENT_DB" && test ! -L "$CURRENT_DB"
PREVIOUS_DB_DIGEST=$(sha256sum "$CURRENT_DB" | cut -d" " -f1)
write_media_phase database-ready
if ! simsctl deploy --database "$PUBLISHED_DB"; then
  disable_restarts
  assert_restarts_disabled
  write_media_phase database-promotion-failed
  JOURNAL_PHASE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["phase"])' /var/lib/simsctl/operation.json)
  CURRENT_DB_DIGEST=$(sha256sum "$CURRENT_DB" | cut -d" " -f1)
  CURRENT_MEDIA_TREE=$(media_tree_digest "$CURRENT_MEDIA")
  RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --status running --services)
  if test "$JOURNAL_PHASE" != recovered ||
    test "$CURRENT_DB_DIGEST" != "$PREVIOUS_DB_DIGEST" ||
    test "$CURRENT_MEDIA_TREE" != "$PREVIOUS_MEDIA_DIGEST|$PREVIOUS_MEDIA_COUNT" ||
    test -n "$RUNNING_SERVICES"; then
    echo "database rollback is uncertain; preserve failure marker and evidence" >&2
    exit 1
  fi
  write_media_phase rolled-back
  exit 1
fi
disable_restarts
assert_restarts_disabled
RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)
test -z "$RUNNING_SERVICES"
if ! test -f "$CURRENT_DB" || test -L "$CURRENT_DB"; then
  write_media_phase database-promotion-failed
  echo "promoted database is missing or is a symlink" >&2
  exit 1
fi
CURRENT_DB_DIGEST=$(sha256sum "$CURRENT_DB" | cut -d" " -f1)
if test "$CURRENT_DB_DIGEST" != "$EXPECTED_DB_DIGEST"; then
  write_media_phase database-promotion-failed
  echo "promoted database digest does not match the approved manifest" >&2
  exit 1
fi
write_media_phase database-deployed
if test -L "$PREVIOUS_ARCHIVE" || { test -e "$PREVIOUS_ARCHIVE" && ! test -f "$PREVIOUS_ARCHIVE"; }; then
  write_media_phase media-promotion-failed
  echo "rollback archive path is unsafe; preserve evidence" >&2
  exit 1
fi
if ! test -f "$PREVIOUS_ARCHIVE" || test "$(sha256sum "$PREVIOUS_ARCHIVE" | cut -d" " -f1)" != "$(sha256sum "$PREVIOUS_ARCHIVE_PIN" | cut -d" " -f1)"; then
  cp -- "$PREVIOUS_ARCHIVE_PIN" "$PREVIOUS_ARCHIVE"
  chmod 0400 "$PREVIOUS_ARCHIVE"
fi
if ! test -f "$PREVIOUS_ARCHIVE" || test "$(sha256sum "$PREVIOUS_ARCHIVE" | cut -d" " -f1)" != "$(sha256sum "$PREVIOUS_ARCHIVE_PIN" | cut -d" " -f1)"; then
  write_media_phase media-promotion-failed
  echo "coherent rollback archive cannot be proven; preserve evidence" >&2
  exit 1
fi
simsctl backup verify "$PREVIOUS_ARCHIVE_NAME"
```

After the database deployment succeeds, move the old media to rollback storage
and promote the fresh tree with same-filesystem renames. If media promotion
fails, restore `PREVIOUS_ARCHIVE_NAME`, which is the coherent pre-change
database/media archive:

```sh
verify_current_media() {
  python3 - "$CURRENT_MEDIA" "$EXPECTED_MEDIA_DIGEST" "$EXPECTED_MEDIA_COUNT" <<'PY'
import hashlib
import sys
from pathlib import Path

root = Path(sys.argv[1])
expected_digest = sys.argv[2]
expected_count = int(sys.argv[3])
if not root.is_dir() or root.is_symlink():
    raise SystemExit("current media root is unsafe")
digest = hashlib.sha256()
count = 0
for item in sorted(root.rglob("*")):
    if item.is_symlink():
        raise SystemExit(f"media symlink: {item}")
    if item.is_dir():
        continue
    if not item.is_file():
        raise SystemExit(f"media member is not a regular file: {item}")
    relative = item.relative_to(root).as_posix().encode()
    file_digest = hashlib.sha256()
    with item.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1_048_576), b""):
            file_digest.update(chunk)
    digest.update(len(relative).to_bytes(8, "big"))
    digest.update(relative)
    digest.update(file_digest.digest())
    count += 1
if (digest.hexdigest(), count) != (expected_digest, expected_count):
    raise SystemExit("current media does not match the approved marker")
PY
}
verify_rollback_restore() {
  disable_restarts
  assert_restarts_disabled
  JOURNAL_PHASE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["phase"])' /var/lib/simsctl/operation.json)
  test "$JOURNAL_PHASE" = complete
  test -f "$CURRENT_DB" && test ! -L "$CURRENT_DB"
  test "$(sha256sum "$CURRENT_DB" | cut -d" " -f1)" = "$PREVIOUS_DB_DIGEST"
  test "$PREVIOUS_MEDIA_STATE" = present || test "$PREVIOUS_MEDIA_STATE" = empty
  test -d "$CURRENT_MEDIA" && test ! -L "$CURRENT_MEDIA"
  CURRENT_MEDIA_TREE=$(media_tree_digest "$CURRENT_MEDIA")
  test "$CURRENT_MEDIA_TREE" = "$PREVIOUS_MEDIA_DIGEST|$PREVIOUS_MEDIA_COUNT"
  if test "$PREVIOUS_MEDIA_STATE" = empty; then
    test "$PREVIOUS_MEDIA_COUNT" -eq 0
  fi
  simsctl backup verify "$PREVIOUS_ARCHIVE_NAME"
  RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --status running --services)
  test -z "$RUNNING_SERVICES"
}
if ! mv -- "$CURRENT_MEDIA" "$ROLLBACK_MEDIA"; then
  write_media_phase media-promotion-failed
  if ! simsctl restore "$PREVIOUS_ARCHIVE_NAME"; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  if ! verify_rollback_restore; then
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
  if ! verify_rollback_restore; then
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
if ! verify_current_media; then
  write_media_phase media-promotion-failed
  echo "current media does not match the approved marker" >&2
  exit 1
fi
if ! test -f "$CURRENT_DB" || test -L "$CURRENT_DB"; then
  write_media_phase database-promotion-failed
  echo "current database is missing or is a symlink before database-promoted" >&2
  exit 1
fi
CURRENT_DB_DIGEST=$(sha256sum "$CURRENT_DB" | cut -d" " -f1)
if test "$CURRENT_DB_DIGEST" != "$EXPECTED_DB_DIGEST"; then
  write_media_phase database-promotion-failed
  echo "current database digest changed before database-promoted" >&2
  exit 1
fi
write_media_phase database-promoted
```
Before ingress issuance, create the required containers without starting them,
disable and assert `restart=no`, then start `legacy-mdns`, frontend and backend.
Wait for their bounded healthchecks while keeping Caddy stopped; this makes the
staging route check meaningful without permitting an uncontrolled restart:

```sh
set -eu
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --no-start --no-deps legacy-mdns frontend backend caddy
disable_restarts
assert_restarts_disabled
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" start legacy-mdns frontend backend
for service in legacy-mdns frontend backend; do
  container=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps -q "$service")
  test -n "$container"
  attempt=1
  status=starting
  while test "$attempt" -le 30; do
    status=$(/usr/bin/docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$container")
    case "$status" in
      healthy) break ;;
      starting) sleep 2 ;;
      *) echo "$service healthcheck failed: $status" >&2; exit 1 ;;
    esac
    attempt=$((attempt + 1))
  done
  test "$status" = healthy
done
```

With the `database-promoted` marker recorded and the three non-Caddy services
healthy, prepare the deferred staging and production ingress checks. Keep
`restart=no` before and after each bootstrap or recreate:

The pre-create and guard control existing containers, but the current
`simsctl ingress bootstrap` implementation can run Compose and recreate Caddy
with `unless-stopped` during issuance. Therefore the operator cannot prove
`restart=no` for that interval. Treat ingress activation as blocked until the
CLI provides a no-recreate/no-start control or an equivalent reviewed safe
operation. The commands below are a controlled diagnostic sequence only; never
claim an accepted activation from their post-bootstrap guard alone.


```sh
set -eu
CANONICAL_HOST=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_CANONICAL_HOST=")))' deploy/.env)
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --no-start --no-deps caddy
disable_restarts
assert_restarts_disabled
simsctl ingress bootstrap staging
disable_restarts
assert_restarts_disabled
openssl s_client -connect "${CANONICAL_HOST}:443" \
  -servername "${CANONICAL_HOST}" -showcerts </dev/null 2>/dev/null \
  | openssl x509 -noout -issuer -subject
```
From each required LAN client, not the Debian host, test the staging canonical
HTTPS status and the legacy QR redirect before stopping staging Caddy:

```sh
set -eu
CANONICAL_HOST=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_CANONICAL_HOST=")))' /opt/sims/deploy/.env)
LEGACY_HOST=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_LEGACY_HOST=")))' /opt/sims/deploy/.env)
TOKEN=AAAAAAAAAAAAAAAAAAAAAAAAAAAA
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT
CANONICAL_STATUS=$(curl --silent --show-error --insecure --output /dev/null \
  --write-out '%{http_code}' "https://${CANONICAL_HOST}/")
test "$CANONICAL_STATUS" = 200
LEGACY_HEADERS="$TMP_DIR/legacy.headers"
LEGACY_BODY="$TMP_DIR/legacy.body"
LEGACY_STATUS=$(curl --silent --show-error --dump-header "$LEGACY_HEADERS" \
  --output "$LEGACY_BODY" --write-out '%{http_code}' \
  "http://${LEGACY_HOST}/qr_code/${TOKEN}")
test "$LEGACY_STATUS" = 308
LOCATION=$(sed -n 's/^[Ll]ocation: //p' "$LEGACY_HEADERS" | tr -d '\r')
test "$LOCATION" = "https://${CANONICAL_HOST}/check-in?token=${TOKEN}"
test ! -s "$LEGACY_BODY"
```

Record the client matrix and stop staging Caddy before changing to production:

```sh
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy
```

Change `.env` to the approved production `SIMS_ACME_CA` and
`SIMS_ACME_STORAGE_MODE=production`, then run the production bootstrap and
trusted handshake. Do not start another service until its result and policy
guard are recorded:

```sh
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --no-start --no-deps caddy
disable_restarts
assert_restarts_disabled
simsctl ingress bootstrap production
disable_restarts
assert_restarts_disabled
openssl s_client -connect "${CANONICAL_HOST}:443" \
  -servername "${CANONICAL_HOST}" \
  -verify_return_error -verify_hostname "${CANONICAL_HOST}" \
  -CAfile /etc/ssl/certs/ca-certificates.crt </dev/null
```

Current `simsctl deploy` behaviour is a blocking limitation: even when the
backend was stopped and `restart=no`, it starts the backend for a health check
and stops it before returning. The stop-state check above proves only that the
backend is stopped at handoff; it cannot prove that no transient start occurred.
Do not record this transaction as accepted until an implementation or runtime
control provides a no-start database promotion path. Any controlled validation
below remains acceptance-blocked until that evidence exists.

After production ingress issuance, reassert `restart=no` for every container
recreated by `simsctl deploy` or `ingress bootstrap`. Reconcile all four required
services with the environment-sanitised commands below, then run the all-service
restart guard after every bootstrap or recreate. Keep `restart=no` while running
the LAN client, media smoke and health checks. If the guard cannot prove
`restart=no`, keep activation blocked and leave services stopped.
Create `legacy-mdns`, frontend, backend and Caddy without starting them. Disable
and assert `restart=no` before starting any service; then run the bounded
`legacy-mdns` healthcheck and all-service readiness check:

```sh
set -eu
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --no-start --no-deps legacy-mdns frontend backend caddy
disable_restarts
assert_restarts_disabled
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" start legacy-mdns frontend backend caddy
MDNS_CONTAINER=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps -q legacy-mdns)
test -n "$MDNS_CONTAINER"
attempt=1
status=starting
while test "$attempt" -le 30; do
  status=$(/usr/bin/docker inspect --format '{{.State.Health.Status}}' "$MDNS_CONTAINER")
  case "$status" in
    healthy) break ;;
    starting) sleep 2 ;;
    *) echo "legacy-mdns healthcheck failed: $status" >&2; exit 1 ;;
  esac
  attempt=$((attempt + 1))
done
test "$status" = healthy
RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)
for service in legacy-mdns frontend backend caddy; do
  case " $RUNNING_SERVICES " in
    *" $service "*) ;;
    *) echo "$service is not running" >&2; exit 1 ;;
  esac
done
for service in frontend backend caddy; do
  container=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps -q "$service")
  test -n "$container"
  attempt=1
  status=starting
  while test "$attempt" -le 30; do
    status=$(/usr/bin/docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$container")
    case "$status" in
      healthy) break ;;
      starting) sleep 2 ;;
      *) echo "$service healthcheck failed: $status" >&2; exit 1 ;;
    esac
    attempt=$((attempt + 1))
  done
  test "$status" = healthy
done
```

After all four services report ready, keep `restart=no` and repeat the required
LAN-client matrix from section 4 against production: canonical HTTPS status and
trusted certificate, legacy mDNS QR redirect with exact `Location` and no
profile/session authorisation, and the approved client DNS/mDNS results. Then
perform a representative non-sensitive media upload and read-back, and record
application health and the returned media result. These checks are an evidence
gate, not an optional smoke test. If any check fails, keep services stopped and
run the activation-failure containment block before touching media or restart
policies.

Only after the LAN, HTTPS, redirect, media and health evidence is complete may
the operator enable restart policies and write `active`:

```sh
disable_restarts
assert_restarts_disabled
if ! enable_restarts || ! assert_restarts_enabled; then
  write_media_phase activation-failed
  if ! disable_restarts || ! assert_restarts_disabled; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  if ! env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  if ! RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps --status running --services); then
    write_media_phase media-rollback-failed
    exit 1
  fi
  if test -n "$RUNNING_SERVICES"; then
    write_media_phase media-rollback-failed
    exit 1
  fi
  exit 1
fi
write_media_phase active
```

If activation or health fails, keep services stopped and record the failure before
rolling back. An existing deployment with no media uses an empty `CURRENT_MEDIA`
directory because the backup contract requires that directory. The rollback
archive therefore restores an empty media tree; it never represents an absent
path:

```sh
set -eu
write_media_phase activation-failed
if ! env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend; then
  write_media_phase media-rollback-failed
  exit 1
fi
if ! RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services); then
  write_media_phase media-rollback-failed
  exit 1
fi
if test -n "$RUNNING_SERVICES"; then
  write_media_phase media-rollback-failed
  exit 1
fi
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
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
JOURNAL_PHASE=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["phase"])' /var/lib/simsctl/operation.json)
test "$JOURNAL_PHASE" = complete
test -f "$CURRENT_DB" && test ! -L "$CURRENT_DB"
test "$(sha256sum "$CURRENT_DB" | cut -d" " -f1)" = "$PREVIOUS_DB_DIGEST"
test "$PREVIOUS_MEDIA_STATE" = present || test "$PREVIOUS_MEDIA_STATE" = empty
test -d "$CURRENT_MEDIA" && test ! -L "$CURRENT_MEDIA"
CURRENT_MEDIA_TREE=$(media_tree_digest "$CURRENT_MEDIA")
test "$CURRENT_MEDIA_TREE" = "$PREVIOUS_MEDIA_DIGEST|$PREVIOUS_MEDIA_COUNT"
if test "$PREVIOUS_MEDIA_STATE" = empty; then
  test "$PREVIOUS_MEDIA_COUNT" -eq 0
fi
simsctl backup verify "$PREVIOUS_ARCHIVE_NAME"
RUNNING_SERVICES=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)
test -z "$RUNNING_SERVICES"
write_media_phase rolled-back
```

Check each move and keep rollback media and failure evidence until the owner
records acceptance; do not delete or merge either tree by hand.

The media phase marker at `MEDIA_PHASE` is durable but is not part of the
`simsctl` operation journal. Its phases are `media-state-recorded`, `staged`,
`services-stopped`, `database-ready`, `database-deployed`,
`rollback-retained`, `media-promoted`, `database-promoted`, `active`,
`activation-failed`, `media-promotion-failed`, `database-promotion-failed`,
`rolled-back` and `media-rollback-failed`. The `previous_media_state` field
records `present` or `empty`, while `PREVIOUS_MEDIA_DIGEST` and
`PREVIOUS_MEDIA_COUNT` bind rollback to the exact pre-change tree; the backup
contract does not represent an absent media path.

If the host stops or a command fails, first stop every service and disable and
assert `restart=no` for every existing Compose container. Then read the media
marker and `/var/lib/simsctl/operation.json`, and rerun the exact approved
database and media digest checks against the paths named by the marker. Use the
following recovery table; it is a procedure, not a permission to edit files by
hand:

Each marker write also stores `PREVIOUS_ARCHIVE_NAME`, `PREVIOUS_DB_DIGEST`,
`PREVIOUS_MEDIA_DIGEST`, `PREVIOUS_MEDIA_COUNT`, `EXPECTED_DB_DIGEST`,
`EXPECTED_MEDIA_DIGEST`, `EXPECTED_MEDIA_COUNT`, `CANDIDATE_MANIFEST_DIGEST`,
`CANDIDATE_DIGEST`, `EXPECTED_MEDIA_MANIFEST_DIGEST`, `CURRENT_DB`,
`CURRENT_MEDIA`, `MEDIA_STAGE`, `ROLLBACK_MEDIA` and `FAILED_MEDIA`, together
with the candidate and media manifest paths and published database and media
paths. The marker is written by the atomic, fsynced JSON procedure above before
any media rename. A missing, changed or unsafe recovery input, or a
candidate/manifest digest mismatch, makes the transaction uncertain: keep
services stopped and escalate rather than reconstructing a path by hand.

| Media phase | Recovery action |
|---|---|
| `media-state-recorded` | No rename has started. Keep services stopped and `restart=no`. If the marker has empty pre-backup archive/digest fields, do not attempt rollback; resume only at the authorised backup boundary. If the fields are populated, verify them before resuming. |
| `staged` | The candidate media copy may be in progress, and the old media is still current. Treat service state as unknown after a copy failure: prove every service stopped and `restart=no` before any retry or recovery. Empty pre-backup archive/digest fields mean that rollback is not yet available: verify or clean the staged path, then resume only from the authorised backup boundary. Otherwise verify the staged tree, then resume the stopped-service handoff or restore the coherent `PREVIOUS_ARCHIVE_NAME`. |
| `services-stopped` | No database or media promotion is expected. Keep the all-service stop and `restart=no` proof. If pre-backup fields are empty, do not restore an archive; resume only from the authorised backup boundary. Otherwise resume the handoff or restore the coherent archive. |
| `database-ready` | Bind the operation journal to this marker before any `simsctl status`; compare release/operation identity, current/previous/staging paths and digests, then prove all services stopped and `restart=no`. The current journal schema lacks those binding fields, so status-driven recovery is blocked until the controller adds them. |
| `database-ready` with operation journal `complete` | Do not let `simsctl status` act until the same marker-journal binding succeeds. The current journal schema lacks release/media identity and digest fields, so keep services stopped, preserve the marker and evidence, and escalate rather than assuming the old database or continuing the handoff. |
| `database-deployed` | This is the mixed state: candidate database with old current media. Keep services stopped, prove the candidate database digest and staged media digest, then continue the captured media renames only. Never activate this state. |
| `rollback-retained` | The old media has moved to `ROLLBACK_MEDIA`, so `CURRENT_MEDIA` may be absent. If `CURRENT_MEDIA` is absent and the verified `MEDIA_STAGE` exists, move it to `CURRENT_MEDIA`; if `CURRENT_MEDIA` exists and `MEDIA_STAGE` is absent, verify the candidate tree and write `media-promoted`; otherwise move `ROLLBACK_MEDIA` back to `CURRENT_MEDIA` and restore `PREVIOUS_ARCHIVE_NAME`. |
| `media-promoted` | Candidate media is current and rollback media remains retained. Keep every service stopped; verify the current media tree and candidate database digest against the approved marker, then write `database-promoted` only when both match. If either check fails, restore the coherent rollback database/media state and preserve the failure marker. |
| `database-promoted` | Candidate database and media are current. Keep services stopped until the digest, health, LAN and media smoke evidence is complete; start the required services with `restart=no`, then run `enable_restarts` and `assert_restarts_enabled` before writing `active`. If the policy check fails, keep activation blocked. |
| `active` | Treat the marker as a claim that activation evidence exists, not as proof after a crash. Recheck release, database and media digests, start the required services with `restart=no` and prove health, then run `enable_restarts` and `assert_restarts_enabled` before retaining `active`. If any check fails, record `activation-failed` and use the approved rollback path. |
| `activation-failed` | Keep services stopped. Complete the recorded `CURRENT_MEDIA` to `FAILED_MEDIA` move, restore `ROLLBACK_MEDIA` and `PREVIOUS_ARCHIVE_NAME`, and write `rolled-back` only after journal, database digest, exact `CURRENT_MEDIA` tree digest/count against `PREVIOUS_MEDIA_DIGEST`/`PREVIOUS_MEDIA_COUNT`, and service-state proof. |
| `media-promotion-failed` | Do not retry activation. If `CURRENT_MEDIA` is absent and `ROLLBACK_MEDIA` exists, restore it with the recorded same-filesystem move; if `CURRENT_MEDIA` is still the old tree, leave it in place; then restore `PREVIOUS_ARCHIVE_NAME` and prove the coherent database and exact previous media tree state. |
| `database-promotion-failed` | Preserve this failure marker. Write `rolled-back` only when the operation journal reports successful recovery, the current database digest equals `PREVIOUS_DB_DIGEST`, the current media tree digest/count equals `PREVIOUS_MEDIA_DIGEST`/`PREVIOUS_MEDIA_COUNT` (including count zero for `empty`), and no service is running. |
| `rolled-back` | Verify the old database and exact previous media tree digest/count, all services stopped and `previous_media_state` preserved. For `empty`, keep the service-owned empty `CURRENT_MEDIA` directory and prove count zero; do not treat it as an absent path. |
| `media-rollback-failed` | Rollback is not proven. Keep every service stopped and every marker, journal, archive, rollback tree and failure tree; escalate to the owner using the incident procedure. Do not activate or delete either tree. |

Keep exactly one unresolved media marker in `/var/lib/sims/operation`. Terminal
`active` or `rolled-back` markers remain there until the owner records
acceptance; unresolved or failure markers are never deleted. After acceptance,
archive the terminal marker outside the active glob, preserving its release
binding and read-only evidence. Run the archive command after the recovery
prelude below has set `MEDIA_PHASE` and `RELEASE_ID` from the validated marker:

```sh
RETAINED_MARKER="/var/lib/sims/retained-migration-evidence/${RELEASE_ID}/$(basename -- "$MEDIA_PHASE")"
test ! -e "$RETAINED_MARKER" && test ! -L "$RETAINED_MARKER"
install -d -m 0500 "$(dirname -- "$RETAINED_MARKER")"
mv -- "$MEDIA_PHASE" "$RETAINED_MARKER"
chmod 0400 "$RETAINED_MARKER"
```

If more than one marker remains in the active operation directory, stop and
escalate; do not select one by timestamp or delete the others.

For a crash, use the following safe first response before applying the phase
action. The journal binding in this prelude must match release and operation
identity, current/previous/staging database paths and both database digests
before status or recovery. The current journal schema does not expose these
fields, so the binding fails closed until the controller adds them.
Read `RELEASE_ID`, `EXPECTED_DB_DIGEST`, `PREVIOUS_DB_DIGEST`,
`PREVIOUS_MEDIA_DIGEST`, `PREVIOUS_MEDIA_COUNT`, `EXPECTED_MEDIA_DIGEST`,
`EXPECTED_MEDIA_COUNT`, `CANDIDATE_MANIFEST_DIGEST`, `CANDIDATE_DIGEST`,
`EXPECTED_MEDIA_MANIFEST_DIGEST`, `MEDIA_PHASE`, `CURRENT_DB`, `CURRENT_MEDIA`,
`MEDIA_STAGE`, `ROLLBACK_MEDIA`, `FAILED_MEDIA`, `PREVIOUS_ARCHIVE_NAME`,
`CANDIDATE_MANIFEST` and `MEDIA_MANIFEST` from the durable marker; do not
guess them:

After `simsctl status` or journal recovery, repeat the restart and stop proof
because recovery may recreate a service; the commands below include that second
proof before any media-phase action.
```sh
set -eu
OPERATION_ROOT=/var/lib/sims/operation
for parent in /var /var/lib /var/lib/sims "$OPERATION_ROOT"; do
  test -d "$parent" && test ! -L "$parent"
done
MARKERS=("$OPERATION_ROOT"/media-release-*.json)
test "${#MARKERS[@]}" -eq 1
MEDIA_PHASE=${MARKERS[0]}
MARKER_NAME=${MEDIA_PHASE##*/}
case "$MARKER_NAME" in
  media-release-*.json) ;;
  *) echo "media marker filename is unsafe" >&2; exit 1 ;;
esac
MARKER_RELEASE_ID=${MARKER_NAME#media-release-}
MARKER_RELEASE_ID=${MARKER_RELEASE_ID%.json}
test -n "$MARKER_RELEASE_ID"
test "$MEDIA_PHASE" = "$OPERATION_ROOT/$MARKER_NAME"
test -f "$MEDIA_PHASE" && test ! -L "$MEDIA_PHASE"
RECOVERY_ASSIGNMENTS=$(python3 - "$MEDIA_PHASE" <<'PY'
import json
import re
import shlex
import sys
from pathlib import Path

marker = Path(sys.argv[1])
marker_match = re.fullmatch(r"media-release-([A-Za-z0-9_-]+)\.json", marker.name)
if marker_match is None:
    raise SystemExit("media marker filename is invalid")
payload = json.loads(marker.read_text(encoding="utf-8"))
path_fields = {
    "database": "PUBLISHED_DB",
    "media": "PUBLISHED_MEDIA",
    "current_database": "CURRENT_DB",
    "current_media": "CURRENT_MEDIA",
    "media_stage": "MEDIA_STAGE",
    "rollback_media": "ROLLBACK_MEDIA",
    "failed_media": "FAILED_MEDIA",
    "candidate_manifest": "CANDIDATE_MANIFEST",
    "media_manifest": "MEDIA_MANIFEST",
}
required = {
    "release_id", "phase", "database", "media", "previous_media_state",
    "previous_archive_name", "previous_db_digest", "previous_media_digest",
    "previous_media_count", "current_database",
    "current_media", "media_stage", "rollback_media", "failed_media",
    "expected_db_digest", "expected_media_digest", "expected_media_count",
    "candidate_manifest", "candidate_manifest_digest", "candidate_digest",
    "media_manifest", "media_manifest_digest",
}
if not isinstance(payload, dict) or not required <= payload.keys():
    raise SystemExit("media marker is missing required recovery fields")
release_id = str(payload["release_id"])
if not re.fullmatch(r"[A-Za-z0-9_-]+", release_id):
    raise SystemExit("media marker release id is invalid")
if release_id != marker_match.group(1):
    raise SystemExit("media marker filename does not match release id")
phase = payload["phase"]
phases = {
    "media-state-recorded", "staged", "services-stopped", "database-ready",
    "database-deployed", "rollback-retained", "media-promoted",
    "database-promoted", "active", "activation-failed",
    "media-promotion-failed", "database-promotion-failed", "rolled-back",
    "media-rollback-failed",
}
if phase not in phases:
    raise SystemExit("media marker phase is invalid")
early_phases = {"media-state-recorded", "staged", "services-stopped"}
if payload["previous_media_state"] not in {"present", "empty", "unknown"}:
    raise SystemExit("media marker previous media state is invalid")
archive_name = payload["previous_archive_name"]
previous_db_digest = payload["previous_db_digest"]
if phase in early_phases and archive_name == "" and previous_db_digest == "":
    pass
elif not re.fullmatch(r"sims-backup-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}\.zip", str(archive_name)):
    raise SystemExit("media marker archive name is invalid")
elif not re.fullmatch(r"[0-9a-f]{64}", str(previous_db_digest)):
    raise SystemExit("media marker previous database digest is invalid")
previous_media_digest = payload["previous_media_digest"]
previous_media_count = payload["previous_media_count"]
if (
    phase == "staged"
    and payload["previous_media_state"] == "unknown"
    and previous_media_digest == ""
    and previous_media_count == 0
):
    pass
elif not isinstance(previous_media_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", previous_media_digest):
    raise SystemExit("media marker previous media digest is invalid")
elif not isinstance(previous_media_count, int) or previous_media_count < 0:
    raise SystemExit("media marker previous media count is invalid")
paths = {key: Path(payload[key]) for key in path_fields}
for key, path in paths.items():
    if not isinstance(payload[key], str) or not path.is_absolute() or any(part in {".", ".."} for part in path.parts):
        raise SystemExit(f"media marker path is invalid: {key}")
    current = Path("/")
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise SystemExit(f"media marker path contains symlink: {key}")
published_db = paths["database"]
published_media = paths["media"]
if (
    published_db.name != "database.sqlite"
    or published_media.name != "media"
    or published_db.parent.name != release_id
    or published_db.parent.parent.name != "published"
    or published_media.parent != published_db.parent
    or len(published_db.parts) < 7
    or published_db.parts[1:3] != ("data", "centres")
):
    raise SystemExit("published database/media paths are outside the managed release root")
candidate_manifest = paths["candidate_manifest"]
media_manifest = paths["media_manifest"]
if (
    candidate_manifest.name != "candidate-manifest.json"
    or media_manifest.name != "media-manifest.jsonl"
    or candidate_manifest.parent != media_manifest.parent
    or candidate_manifest.parent.name == ""
    or candidate_manifest.parent.parent.name != "published-runs"
    or candidate_manifest.parts[1:3] != ("data", "centres")
    or candidate_manifest.parts[3] != published_db.parts[3]
):
    raise SystemExit("manifest paths are outside the managed publication root")
expected_paths = {
    "current_database": Path("/var/lib/sims/current/database.sqlite"),
    "current_media": Path("/var/lib/sims/current/media"),
    "media_stage": Path(f"/var/lib/sims/staging/media-{release_id}"),
    "rollback_media": Path(f"/var/lib/sims/rollback/media-{release_id}"),
    "failed_media": Path(f"/var/lib/sims/rollback/failed-media-{release_id}"),
}
for key, expected in expected_paths.items():
    if paths[key] != expected:
        raise SystemExit(f"media marker path is not the managed {key} path")
for key in (
    "expected_db_digest", "expected_media_digest",
    "candidate_manifest_digest", "candidate_digest", "media_manifest_digest",
):
    value = payload[key]
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise SystemExit(f"media marker digest is invalid: {key}")
if not isinstance(payload["expected_media_count"], int) or payload["expected_media_count"] < 0:
    raise SystemExit("media marker media count is invalid")
for key, shell_name in path_fields.items():
    print(f"{shell_name}={shlex.quote(payload[key])}")
print(f"RELEASE_ID={shlex.quote(release_id)}")
print(f"MEDIA_MARKER_PHASE={shlex.quote(payload['phase'])}")
print(f"PREVIOUS_MEDIA_STATE={shlex.quote(payload['previous_media_state'])}")
print(f"PREVIOUS_ARCHIVE_NAME={shlex.quote(payload['previous_archive_name'])}")
print(f"PREVIOUS_DB_DIGEST={shlex.quote(payload['previous_db_digest'])}")
print(f"PREVIOUS_MEDIA_DIGEST={shlex.quote(payload['previous_media_digest'])}")
print(f"PREVIOUS_MEDIA_COUNT={payload['previous_media_count']}")
print(f"EXPECTED_DB_DIGEST={shlex.quote(payload['expected_db_digest'])}")
print(f"EXPECTED_MEDIA_DIGEST={shlex.quote(payload['expected_media_digest'])}")
print(f"EXPECTED_MEDIA_COUNT={payload['expected_media_count']}")
print(f"CANDIDATE_MANIFEST_DIGEST={shlex.quote(payload['candidate_manifest_digest'])}")
print(f"CANDIDATE_DIGEST={shlex.quote(payload['candidate_digest'])}")
print(f"EXPECTED_MEDIA_MANIFEST_DIGEST={shlex.quote(payload['media_manifest_digest'])}")
PY
) || { echo "media marker validation failed" >&2; exit 1; }
eval "$RECOVERY_ASSIGNMENTS"
test "$RELEASE_ID" = "$MARKER_RELEASE_ID"
test "$MEDIA_PHASE" = "/var/lib/sims/operation/media-release-${RELEASE_ID}.json"
case "$MEDIA_MARKER_PHASE" in
  media-state-recorded|staged|services-stopped|database-ready|database-deployed|rollback-retained|media-promoted|database-promoted|active|activation-failed|media-promotion-failed|database-promotion-failed|rolled-back|media-rollback-failed) ;;
  *) echo "unknown media marker phase" >&2; exit 1 ;;
esac
COMPOSE_PROJECT=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_COMPOSE_PROJECT=([A-Za-z0-9_-]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
test -n "$COMPOSE_PROJECT"
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend
test -z "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)"
JOURNAL_BINDING=$(python3 - /var/lib/simsctl/operation.json "$RELEASE_ID" "$CURRENT_DB" "$MEDIA_STAGE" "$PREVIOUS_DB_DIGEST" "$EXPECTED_DB_DIGEST" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

journal = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
release_id, current_db, media_stage, previous_digest, expected_digest = sys.argv[2:]
data_root = Path(current_db).parent.parent
expected_previous = str(data_root / "rollback" / "database.sqlite")
expected_staging = str(Path(media_stage).parent / "database.sqlite")
required = {
    "release_id": release_id,
    "operation_id": f"media-release-{release_id}",
    "database": current_db,
    "previous": expected_previous,
    "staging": expected_staging,
    "previous_db_digest": previous_digest,
    "database_digest": expected_digest,
}
if any(journal.get(key) != value for key, value in required.items()):
    raise SystemExit("operation journal is not bound to the media marker")
previous_path = Path(journal["previous"])
if not previous_path.is_file() or hashlib.sha256(previous_path.read_bytes()).hexdigest() != previous_digest:
    raise SystemExit("operation journal previous database digest does not match")
print(journal.get("phase", ""))
PY
)
case "$JOURNAL_BINDING" in
  staged|promoted|complete|rollback_pending|recovered) ;;
  *) echo "operation journal phase is not recoverable" >&2; exit 1 ;;
esac
python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["phase"])' /var/lib/simsctl/operation.json
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" stop caddy legacy-mdns frontend backend
test -z "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services)"
test "$(sha256sum "$CANDIDATE_MANIFEST" | cut -d" " -f1)" = "$CANDIDATE_MANIFEST_DIGEST"
test "$(sha256sum "$MEDIA_MANIFEST" | cut -d" " -f1)" = "$EXPECTED_MEDIA_MANIFEST_DIGEST"
test "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["candidate_digest"])' "$CANDIDATE_MANIFEST")" = "$CANDIDATE_DIGEST"
test "${#EXPECTED_MEDIA_DIGEST}" -eq 64
test "$EXPECTED_MEDIA_COUNT" -ge 0
test "${#PREVIOUS_MEDIA_DIGEST}" -eq 64
test "$PREVIOUS_MEDIA_COUNT" -ge 0
```

If `CURRENT_MEDIA` is absent after `rollback-retained`, do not create it by
hand: complete the verified `MEDIA_STAGE` rename or restore `ROLLBACK_MEDIA`
as the table requires. If the previous state was `empty`, the archive restore
must leave an empty service-owned directory. Run the exact media manifest check
against the resulting `CURRENT_MEDIA` and compare `CURRENT_DB` with the
approved database digest before writing any later marker. Activation is
permitted only after `active` evidence is recorded; a failed or uncertain
rollback remains blocked and must be escalated.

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
rehearsal run directory per centre. Snapshot evidence is sealed read-only. A
successful/sealed rehearsal output is also retained read-only (run mode `0500`,
root and directories `0500`, files `0400`); a blocked or failed rehearsal that
returns before sealing remains mutable operator-protected evidence (run mode
`0700`, root and directories `0700`, files `0600`). Neither rehearsal result is
authorised custody or publication evidence or can pass `publish-check`. Keep any
authorised final run in a separate run path. The commands require explicit source
and destination arguments:

The migration CLI accepts dedicated external paths. `simsctl deploy` rejects a
selected database inside the managed `/var/lib/sims` or `/var/backups/sims`
trees, and requires an absolute regular non-symlink file; it does not reject
every descendant of `/srv`. Use a local filesystem handoff root such as
`/data/centres/CENTRE`, with dedicated path components and no symlinked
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
archive when `--archive` and `--passphrase-file` are provided. A successful
sealed rehearsal is retained read-only (run mode `0500`, root and directories
`0500`, files `0400`). If the runner returns blocked or failed before sealing,
the retained rehearsal evidence remains mutable operator-protected (run mode
`0700`, root and directories `0700`, files `0600`); it is not custody or
publication evidence and cannot pass `publish-check`. Its final report contains
source comparison and reconciliation result. Its target is at
`/data/centres/CENTRE/runs/REHEARSAL_ID/target/database.sqlite`.

The generic `compare` command compares physical table names and is not a migration
approval check: without same-schema projection files it will report `BLOCKED` for a
legacy source and a v2 target. Do not use that result as evidence of migration
failure or success.

An authorised process must produce and seal a final run before evidence
transfer. The mutable `REHEARSAL_ID` directory is not that run and must not be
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

After the external approval and TOTP audit gate succeeds, stop external workers
that can write the database or media, but keep the backend running until
`simsctl restore` starts its controlled stop and restore. Confirm the archive
name, off-VM receipt and passphrase custody. This documented restore rehearsal
requires the backend to be running before the restore, so `restore` performs
its backend readiness and database read check and returns the service to its
prior running state.

The post-restore guard is mandatory because controller recovery may recreate the
backend or change its container policy. If the prior service state was stopped,
stop it after the guard and prove all services stopped before continuing.


```sh
set -eu
COMPOSE_PROJECT=$(python3 -c 'import re, sys; text=open(sys.argv[1], encoding="utf-8").read(); match=re.search(r"^SIMS_COMPOSE_PROJECT=([A-Za-z0-9_-]+)$", text, re.MULTILINE); print(match.group(1) if match else "")' deploy/.env)
test -n "$COMPOSE_PROJECT"
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
test -n "$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --status running --services backend)"
simsctl restore sims-backup-YYYYMMDDTHHMMSSZ-32HEX.zip
CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$CONTAINERS"; then
  /usr/bin/docker update --restart=no $CONTAINERS
fi
for container in $CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
BACKEND_CONTAINER=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps -q backend)
test -n "$BACKEND_CONTAINER"
attempt=1
status=starting
while test "$attempt" -le 30; do
  status=$(/usr/bin/docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$BACKEND_CONTAINER")
  case "$status" in
    healthy) break ;;
    starting) sleep 2 ;;
    *) echo "backend restore healthcheck failed: $status" >&2; exit 1 ;;
  esac
  attempt=$((attempt + 1))
done
test "$status" = healthy
```

`restore` verifies the encrypted archive, expected image and current schema before
atomically staging and promoting database, media, retained evidence and the
application secret. It health-checks the backend when the precondition above is
met and restores the previous state if promotion or health fails. This
documented restore acceptance path requires the backend to be running before
the command; do not use it with a stopped backend because no stopped-state
restore evidence procedure is defined here.
required. If the operation journal reports an interrupted restore or backup,
do not run `simsctl status` until the marker-journal binding procedure above
passes. After `simsctl status`, repeat the all-service `restart=no` and stopped
proof from the recovery prelude before rerunning restore or backup; do not let
status mutation stand without this re-guard. Never delete journal or rollback
files by hand.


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
5. Recreate frontend and backend with a controlled Compose operation. Do not use
`up` because it can start dependencies before the restart guard:

```sh
set -eu
COMPOSE_PROJECT=$(python3 -c 'from pathlib import Path; import sys; print(next(line.split("=", 1)[1] for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("SIMS_COMPOSE_PROJECT=")))' deploy/.env)
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" create --force-recreate --no-start --no-deps frontend backend >/dev/null
UPGRADE_CONTAINERS=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" ps --all -q)
if test -n "$UPGRADE_CONTAINERS"; then
  /usr/bin/docker update --restart=no $UPGRADE_CONTAINERS
fi
for container in $UPGRADE_CONTAINERS; do
  test "$(/usr/bin/docker inspect --format '{{.HostConfig.RestartPolicy.Name}}' "$container")" = no
done
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
  docker compose --env-file deploy/.env -f deploy/compose.yml \
  -p "$COMPOSE_PROJECT" start frontend backend
for service in frontend backend; do
  container=$(env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME="$HOME" \
    docker compose --env-file deploy/.env -f deploy/compose.yml \
    -p "$COMPOSE_PROJECT" ps -q "$service")
  test -n "$container"
  attempt=1
  status=starting
  while test "$attempt" -le 30; do
    status=$(/usr/bin/docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}missing{{end}}' "$container")
    case "$status" in
      healthy) break ;;
      starting) sleep 2 ;;
      *) echo "$service healthcheck failed: $status" >&2; exit 1 ;;
    esac
    attempt=$((attempt + 1))
  done
  test "$status" = healthy
done
```

6. Test the canonical HTTPS `/` route, login, a representative read and one
approved write from a LAN client while the upgraded frontend and backend remain
under the verified restart guard.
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
      `restart=no` before the transaction and after each recreate; `legacy-mdns`,
      frontend, backend and Caddy were started and checked while `restart=no`
      after the `database-promoted` marker and digest match; then
      `unless-stopped` was enabled and asserted before `active`. The crash
      recovery record proves this ordering and policy state; otherwise acceptance
      is blocked.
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
      the candidate `media_sha256` and `media_file_count` match the published,
      staged and current media trees under the exact `_media_tree_digest`
      contract; the phase marker records database/media release match.
- [ ] Media promotion and any rollback result are recorded, including failure
      phase or recovery evidence; rollback media remains until owner acceptance.
- [ ] Post-activation LAN media smoke evidence proves representative upload,
      read-back and application health with the promoted database release.

Record evidence outside Git in the centre's approved evidence store. Do not add
customer data, raw databases, passphrases, tokens or extracted backup payloads to
this repository.
