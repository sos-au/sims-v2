# SIMS offline and LAN operations runbook

This runbook covers the Debian host profile in this repository. It is an operator
procedure, not a claim that a centre deployment has passed acceptance. An isolated
Compose-first smoke test ran on the Debian test VM: it created a disposable
previous-head database, verified a pre-migration backup, upgraded to the current
Alembic head, started health-gated Caddy, mDNS, frontend and backend services, and
confirmed that a forced migration failure left the backend stopped. The smoke test
used separate test data, high test ports, bridge-mode mDNS and cached images; it
does not prove host-network mDNS, ports 80/443, certificate issuance, firewall,
LAN-client, off-VM transfer or restore readiness. Host-only checks on macOS have
not been performed and must not be recorded as passed.

The public runtime command is `deploy/simsctl`. It is a thin wrapper around the
production Compose project:

- `simsctl update` builds the declared images, creates an encrypted backup, stops
  the backend, runs the Compose `migrate` service (`python -m alembic upgrade head`),
  starts the Compose services and waits for their health checks.
- `simsctl backup`, `simsctl backup verify ARCHIVE`, `simsctl restore ARCHIVE`,
  `simsctl status` and `simsctl logs [service]` provide the supported runtime
  operations.
- `simsctl tour-eoi-sync [--force]` runs the optional tour EOI pull sync inside
  the running backend container (section 10).
- `deploy/setup-host.sh` contains rare host bootstrap tasks such as `init`,
  `doctor`, firewall installation and ingress bootstrap. Those tasks are not part
  of the public runtime command surface.

Legacy migration remains a separate, one-time per-centre process. Run
`python -m app.legacy_migration` with explicit source, run and destination paths;
review its protected report before handing the resulting database and media to
the runtime deployment.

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
Caddy binds host ports 80 and 443, and Avahi uses UDP 5353. The host-only
`deploy/setup-host.sh firewall install` permits web traffic only from
`SIMS_LAN_CIDRS`, permits SSH only from `SIMS_ADMIN_CIDR`, permits mDNS only from
the configured LAN CIDRs and drops other input. The host-only
`deploy/setup-host.sh doctor` rejects IPv6 listeners for ports 80 and 443 and
checks that the expected IPv4 address is on `SIMS_LAN_INTERFACE`. Do not add IPv6
publishing or an Internet-facing firewall exception.

The application is intended for LAN operation without a hosted application
service. Its only outbound runtime call is the optional, read-only tour EOI
pull sync described in section 10 and
[Decision 038](../docs/decisions/038-tour-eoi-pull-sync.md). Caddy owns certificate issuance and renewal through Cloudflare DNS-01,
with persistent certificate data and configuration volumes. Use
`deploy/setup-host.sh ingress bootstrap staging|production` for a controlled
first issuance. Do not run that connected operation on a fully disconnected
host, and do not claim disconnected renewal readiness.

## 2. Debian host preparation

Use a dedicated Debian host with a local filesystem for the data tree. The controller
rejects NFS, CIFS, SMB3, FUSE-backed filesystems (including `fuseblk`), and SSHFS.
The deployment preflight runs before the transaction. Keep the repository at
`/opt/sims` in the examples below.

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
systemctl disable --now avahi-daemon.socket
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
repository source and installed versions in build evidence. `simsctl update` uses
Dockerfile network fetches (`--pull`, package indexes and language package
installs) during its image-build stage. It is therefore a connected build
activity, not an air-gapped image import workflow. Complete and record the build
before removing build egress. This repository has no image export/import command.
Build networking is host-only during trusted image builds so package indexes
remain reachable on hosts with a Docker bridge that cannot route IPv6. Runtime
service networks and the migration service's `network_mode: none` are unchanged.

## 3. Files, secrets and ownership

`deploy/simsctl` is the public runtime boundary. `deploy/setup-host.sh` supplies
rare host bootstrap and safety checks. Both scripts read only `deploy/.env` (or
the path selected with `SIMSCTL_DEPLOY_DIR`) and reject shell metacharacters,
duplicate keys, unknown keys, symlinks and permissions broader than `0600`.

The normal layout is:

```text
/opt/sims/deploy/.env                         root-owned, mode 0600
/var/lib/sims/current/database.sqlite         current database, service-owned
/var/lib/sims/current/media/                  current media, service-owned
/var/lib/sims/staging/                        temporary host workspace
/var/lib/sims/rollback/                       short-lived rollback snapshot
/var/lib/sims/runs/                           bounded migration run records
/var/lib/sims/retained-migration-evidence/    optional retained evidence
/var/backups/sims/                            encrypted backup archives
/etc/sims/backup-passphrase                   service-owned, mode 0600
/run/lock/simsctl.lock                        operator lock
/var/lib/simsctl/operation.json               durable operation journal
```

Initialise the host configuration as root from `/opt/sims`:

```sh
cd /opt/sims
chmod 0755 deploy/simsctl deploy/setup-host.sh
export PATH=/opt/sims/deploy:$PATH
deploy/setup-host.sh init
```

`init` copies `deploy/.env.example`, creates a random application secret and
creates the random backup passphrase at the configured absolute path with mode
`0600`. Never paste either value into a ticket, shell transcript or chat.

Edit `/opt/sims/deploy/.env` and set every required key. In particular set the
approved canonical and legacy host names, IPv4 topology, ACME email and CA,
Cloudflare DNS-01 token, application revision, persistent paths, fixed service
identity and bounded byte/file limits. No release-specific schema setting is
accepted; Alembic records the actual database revision. The `SIMS_TOUR_EOI_*`
keys are optional and leave the tour EOI integration off as shipped; see
section 10.

For an existing `.env` from before this cutover, remove any
`SIMS_SCHEMA_REVISION=...` line before the first `simsctl update`. The key is no
longer accepted or read; do not replace it with another schema setting.

The service identity is fixed at UID/GID `10001`. Do not change `SIMS_UID` or
`SIMS_GID`; the host setup script rejects another identity. Do not place the data
or backup paths inside one another. The operator creates directories with mode
`0700` and service ownership.
## 4. DNS, PfSense and mDNS

Use the per-centre values in `deploy/.env`. Create unicast A records for
`SIMS_CANONICAL_HOST` and `SIMS_LEGACY_HOST` with the same approved LAN IPv4
address. Do not create router NAT or port forwards for 80, 443 or 5353, do not
publish a public AAAA record and keep Cloudflare DNS-only with no proxy, Tunnel
or Access route.

The `legacy-mdns` Compose service uses host networking and owns UDP 5353 through
its containerised Avahi daemon. Do not run a host `avahi-daemon` at the same time.
The Compose healthcheck proves the daemon is running; client acceptance must also
use the actual mDNS implementation on macOS, iOS, Windows and Android.

After `simsctl update` reports healthy services, verify from each supported client:

1. Resolve `SIMS_CANONICAL_HOST` through the centre resolver and open its
   canonical HTTPS URL. The A answer must be `SIMS_EXPECTED_LAN_IP` and the
   certificate must be trusted.
2. Resolve `SIMS_LEGACY_HOST` through mDNS and open a non-sensitive test
   `/qr_code/` URL. It must redirect to the canonical HTTPS check-in route
   without exposing profile content.
3. Record the client OS/version, browser or scanner, resolver, A answer,
   timestamp and result. Do not replace these checks with `curl --resolve`, a
   hosts-file override or a fixed IP.
## 5. Build and start the stack

`simsctl update` is the only routine production activation command. Run it from
the repository root after DNS, host packages, secrets and firewall preparation:

```sh
cd /opt/sims
simsctl update
```

The wrapper performs this sequence under one operator lock:

1. Validate the host configuration, paths, filesystem, free space and current
   database.
2. Validate the production Compose file and build the declared Caddy, mDNS,
   frontend and backend images.
3. Run the backup profile. The backup service checkpoints the current database
   and writes an encrypted, self-describing archive.
4. Stop the backend writer.
5. Run `docker compose --profile maintenance run --rm migrate`. The one-shot
   service executes `python -m alembic upgrade head` against the persistent
   `/data/database.sqlite`.
6. Run `docker compose up -d --wait`. Compose starts Caddy, `legacy-mdns`,
   frontend and backend and waits for their health checks; backend and frontend
   startup is health-gated.
7. Run the backend integrity and health check, then clear the operation journal.

Do not run a separate host migration command for routine releases. Do not start
the backend manually between the backup and migration steps. If migration fails,
the backend remains stopped; keep the backup archive and redacted logs, correct
the release or restore the verified archive, then rerun the controlled update.
If a health check fails, inspect `simsctl logs`, keep the failed state contained
and do not bypass Compose health gates.

For first certificate issuance, use the host-only staging bootstrap while
connected:

```sh
deploy/setup-host.sh ingress bootstrap staging
```

After the staging handshake and client checks pass, set the production ACME
configuration and run `simsctl update`. Caddy stores certificates in persistent
mode-selected volumes and renews them when connected. A force-renew failure
exercise is not a routine acceptance gate; monitor certificate expiry and
redacted Caddy logs instead.
## 6. HTTPS, redirects and logging controls

Caddy is configured in `deploy/Caddyfile` as follows:

- `http://SIMS_LEGACY_HOST/qr_code/<28-character-token>` returns a 308 redirect to
  `https://SIMS_CANONICAL_HOST/check-in?token=<token>`.
- Encoded or malformed legacy QR paths return 404. Other legacy paths return a 308
  redirect to the canonical HTTPS host, preserving the path and query.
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


## 7. Legacy migration boundary

Legacy migration is not a production update path and is not called by Compose,
Caddy or `simsctl`. Run the separate CLI with explicit source, run and target
paths:

```sh
cd /opt/sims/apps/backend
uv run --locked python -m app.legacy_migration rehearse \
  --source-db /absolute/source.sqlite \
  --source-media /absolute/source-media \
  --run-path /absolute/migration-run \
  --destination-db /absolute/rehearsal.sqlite
```

Use the migration CLI's inspect, snapshot, rehearse, compare, report and
publish-check commands as required by the centre's migration record. Do not
point it at `/var/lib/sims/current` during rehearsal. A successful reviewed
migration produces the database, media and protected evidence separately from
the runtime stack.
## 8. Legacy migration handoff

The legacy workflow produces a new database, media tree and protected evidence
outside the running production stack. Keep its source database immutable and
keep its run directory outside `/var/lib/sims`.

After the centre owner reviews the migration report and publish check:

1. Stop writers and place the reviewed database and media in the production
   current-data handoff location with service ownership and no symlinks.
2. Keep the retained migration evidence under
   `/var/lib/sims/retained-migration-evidence`.
3. Run `simsctl update`. It creates a backup of the pre-handoff state, runs the
   current Alembic migrations in the Compose `migrate` service, starts the full
   stack and waits for health.

Do not copy an extracted backup payload into the current data directory. Do not
run legacy migration against the live database. If the report is blocked or the
handoff is incomplete, do not run `simsctl update`.
## 9. Backup, off-VM copy and restore

The backup service uses the configured persistent data, backup and passphrase
paths. The shipped defaults are:

```text
SIMS_DATA_DIR=/var/lib/sims
SIMS_BACKUP_DIR=/var/backups/sims
SIMS_BACKUP_PASSPHRASE_FILE=/etc/sims/backup-passphrase
```

`simsctl backup` quiesces the backend writer, checkpoints SQLite, reads the
database revision from `alembic_version`, copies database/media/evidence and the
application secret into restricted temporary state, writes checksums and
encrypts the payload in an AES-encrypted ZIP. The archive is verified before it
is retained. Temporary plaintext is removed. The archive remains sensitive.

Run an approved backup and verify a named archive:

```sh
simsctl backup
simsctl backup verify sims-backup-YYYYMMDDTHHMMSSZ-32HEX.zip
```

The centre's external approval and TOTP audit gate must run before backup,
restore, image update, rollback or off-VM transfer. Record the operator,
approver, UTC time, command, archive, application revision, database revision,
image revision and audit event. Never record tokens, passphrases or customer
data.

The backup systemd timer (`deploy/systemd/sims-backup.timer`) runs the same
public `simsctl backup` command. Keep it disabled
until the centre's external approval gate wraps unattended execution and its
evidence is tested. The timer applies retention but does not create an off-VM
copy.

Every `simsctl` and `deploy/setup-host.sh` command takes the operator lock
(`/run/lock/simsctl.lock`). By default a command fails at once with
`another operation is running` while another command holds it. Set the
`SIMSCTL_LOCK_WAIT` environment variable (not a `.env` key) to a whole number
of seconds, up to 99999, to wait that long for the lock instead, for example
`SIMSCTL_LOCK_WAIT=60 simsctl backup`. Unset or `0` keeps the fail-fast
default. The backup service sets `SIMSCTL_LOCK_WAIT=600`, so a timer-run backup
that starts during a tour EOI sync (section 10) waits for the sync to finish
instead of failing. Ten minutes covers a whole sync run, which systemd stops
after 10 minutes.

Copy only the encrypted ZIP to an approved off-VM destination. Transfer the
passphrase through a separate approved channel. Record the archive size,
SHA-256, recipient, receipt, retention and next restore date. Never copy
`database.sqlite`, media, extracted payloads or the passphrase together.

`simsctl restore ARCHIVE` verifies the encrypted archive, configured backend
image and database integrity before it atomically restores database, media,
retained evidence and application secret. If the backend was running, restore
stops it and health-checks the restored backend before returning to the prior
state. If it was stopped, restore leaves it stopped. Preserve the archive and
operation journal if recovery reports an error; do not delete rollback files by
hand.
## 10. Tour EOI sync

The Tour EOIs page mirrors every configured location's submissions, answers and
questions from the tour EOI system. Under
[Decision 038](../docs/decisions/038-tour-eoi-pull-sync.md) the backend makes one
read-only HTTPS `GET` per configured location to the tour EOI integration API,
authenticated with an API key. It makes no other Internet call. A failed or
partial fetch changes nothing: the last national mirror stays in place and the
page shows the failed run.

**Configure from SIMS:** sign in as a national admin and open **Settings → Tour EOI feed**.
Enter the feed origin (normally `https://tour-eoi.azurewebsites.net`), its API key,
and the source location → SIMS centre mappings. Choose whether to include guest
EOIs and whether to schedule refreshes, set the interval, then save.
To fetch immediately, use **Tour EOIs → Refresh now** with tour sync access.
Saving settings does not itself start a fetch or grant access to EOI records.

- SIMS accepts the official feed or the installation's operator-approved URL.
  Changing the destination requires a new key or explicit removal of the old
  one, so a key is never silently forwarded to a different service.
- Obtain a `teoi_` key authorised for every selected source from the EOI
  operator. Guest access must also be granted upstream. Never paste the key
  into a ticket, shell transcript or chat. SIMS does not display a stored key.
  Leave the replacement field blank to keep it. Removing it disconnects the
  feed without deleting previously synced EOIs.
- Existing installations keep their deployment defaults until the first save.
  After that, the saved configuration is authoritative for manual and scheduled
  fetches, including when a key is removed. No per-change restart, image build
  or deployment edit is needed.
- Map each upstream location slug to the local SIMS centre that owns its Tour
  EOI view. The complete set is fetched and committed atomically.
- The schedule interval is 15 to 1,440 minutes. A scheduled sync is due once
  that many minutes have passed since the last successful sync. After a failure
  it is retried after 30 minutes, then 60, 120 and so on, up to the interval.
  While the URL and key are set, users with `tour_eoi.sync` can still use
  **Refresh now** with scheduling off.
- Saving an unchanged mapping preserves the installation's existing identity
  matching rules. If any mapped centre is missing or inactive, the whole
  sync stops before contacting the feed.
- SIMS uses the verified EOI reference to look up a numeric legacy sevadar ID,
  an exact SIMS card ID, or the unpadded sequence of a card issued to a new
  SIMS v2 sevadar. Short card sequences only match within the configured home
  centres. On the **Sydney form** (not Sydney Regional), if there is no local
  candidate, SIMS also checks other home centres for an exact full card or
  legacy ID. An active visitor with a unique match and matching initials is
  listed under Sydney in allocation; their SIMS home centre does not change.
  If these lookups identify different people, the EOI is
  **Ambiguous**: neither person is linked or credited in the coverage report.
  A single candidate must have matching initials to appear as matched.
  Guest EOIs and the planner's separate name/phone review are unchanged.
- After updating SIMS, select **Tour EOIs → Refresh now** to recheck existing
  submissions. No Tour EOI release, new feed field, upload or applicant action
  is needed for submitted, verified EOIs. A person who cannot verify on the
  EOI form should first have their participant access checked in Tour EOI.
- The **Sevadars → Tour Seva history** column lists each recorded Master Tour
  assignment, including past tours and event-only roster days linked to a
  readable SIMS profile. The **Last tour seva** filter still uses the latest
  tour assignment.
- The saved key is encrypted. Preserve the installation's existing
  `SIMS_SECRET_KEY` securely for recovery. For standalone SQLite installations
  without a deployment secret, preserve the private `.tour-eoi-wrapping-key`
  file beside the database separately from shared database copies. If the
  wrapping key is lost or rotated, a national admin can enter a replacement
  feed credential. Do not export or distribute the wrapping key with reports.

### Enable national tour allocation

1. Deploy the companion **tour-eoi** service first. Leave its existing
   verified-only endpoint and its location grants alone. Give a dedicated SIMS
   planning key access to the new allocation endpoint: its digest must be in
   both `INTEGRATION_API_KEY_SHA256S` and `INTEGRATION_GUEST_KEY_SHA256S`.
   Allow the chosen source slugs in `INTEGRATION_ALLOCATION_LOCATIONS`. Do not
   reuse a legacy consumer's credential for national guest access.
2. Back up the SIMS database, apply the release's migrations through Alembic head,
   and configure the mapping and guest toggle shown above. Keep the original
   single-site slug and centre code unchanged during the first sync so existing
   mirror rows retain their identities. Use the **actual centre codes** in this
   installation. With guests disabled, SIMS continues to use the verified-only
   endpoint, whose key must have access to the locations requested.

   For a **Melbourne-only SIMS database** without interstate centre records,
   map `melbourne`, `adelaide`, `tasmania` and `darwin` to `MEL` in the form.
   The code after the colon selects local mirror storage. The source form
   still determines the visitor's origin; its numeric IDs are never matched
   against unrelated Melbourne people. Only the configured sources are synced.
3. Run `simsctl tour-eoi-sync --force` and check the status and warnings before
   planning. If any source is missing, not authorised or malformed, no centre
   is refreshed. A successful but suspiciously empty/shrunken source is flagged;
   retained missing records cannot be allocated.
4. In **Tour EOIs → Allocation**, current Master Tour events with saved seva
   demand or placements appear first. Use **Continue allocation** to reopen
   the event's roster directly, including plans started by another planner.
   To start a different tour, choose its host and Master Tour event, then
   select **Next**. You can bookmark
   the table or use **Change tour or event** to switch. Set the required
   headcount on the event's allocatable areas before assigning.
   A national tour planner can plan and confirm assignments across hosts. Any
   national role that holds `tour_eoi.read`, `tour_eoi.allocate` and
   `tour.manage` is a national tour planner, whatever its name; National
   administrator holds them by default. A
   Tour Coordinator can plan, confirm and read the event roster only for their
   assigned host tours. A contributing centre is not itself a host grant.
5. The allocation table shows each applicant’s current seva beside their placement.
   **Last Tour Seva** lists each area served in the two calendar years before
   the selected event, newest year first. For a 2027 event, a person who served
   in Security in both years appears as **Security (2026)** and **Security (2025)**.
   Filtering by **Security** finds people who served in either year.
   Use **Placement status** to see who is assigned
   or unassigned. Attendance counts distinct days attended in the last 12 months
   by default. Choose a shorter period or select **Custom dates** and apply a
   start and end date. Both dates are included. The roster counts and attendance
   filter use the same period. If SIMS has no readable attendance for someone
   by the end of that period, their count is **Unavailable**. Someone with
   earlier recorded attendance but no days in the period has **0 days**. A filter uses only people with
   data for that field, regardless of source centre. For example, an Adelaide
   applicant without attendance can still match an age filter if their age
   is known. To find missing data explicitly, choose **Unavailable** or
   **Age unknown**; **None recorded** means SIMS checked and found no seva.
   The **Source centre** filter includes each configured source for the host,
   even when it has **0 eligible** applicants in the local roster. That count
   is not a count of all EOIs submitted upstream. If a guest-form centre such
   as Tasmania or Darwin unexpectedly shows zero, open **EOI feed details** and
   check the guest feed and the last successful sync before assuming nobody applied.
   Use **Assign area** in the table to open an editor beneath that person, or
   select checkboxes to assign several people together.
   Open **Seva area** to browse, or type part of an area or parent name.
   Each option shows its remaining places. Choose an area and a **Seva role**.
   Sydney-hosted tours offer the full SIMS seva-role list, including for visiting
   applicants. Melbourne and Perth offer **Sevadar**, **Head Incharge**, and
   **Second Incharge**. Melbourne also offers **Third IC** and **Secondary Sevadar**.
   **Sevadar** is the default for every host. A bulk
   assignment applies the same area and role to everyone selected.
   Use **Assign seva** to save. To change a draft role later, open **Allocations → Edit**.
   Full areas and duplicate placements cannot be selected. A person may serve
   in multiple distinct areas for the same event; each area counts once per
   person. The selected area must have a place for everyone in a bulk assignment.
   To take someone off one area, choose **Remove** beside that area in their
   **Tour placement** cell, then confirm **Remove placement**. This frees one
   place and keeps the person's EOI and any other placements.
   Selecting people does not save a placement. Linked SIMS records can show
   a profile photo, attendance and seva history; an unavailable photo shows
   initials instead. Missing local history does not disqualify a visitor.
6. To add contact details from a source centre's roster, open **Import applicant
   contacts or review SIMS matches**, choose the **Contact source location**
   (e.g. Adelaide for the Melbourne tour), and upload one Excel (`.xlsx`,
   single sheet) or CSV file per location.
   Use the columns `first_name,last_name,phone_number,location,id` and format
   phone numbers and IDs as text. Use the exact EOI reference ID, or the
   submission ID shown in the roster for a guest. Review the skipped rows after
   import. Blank fields leave existing contact details untouched; a row with
   no contact details is skipped. Uploading does not create sevadars or alter
   placements. Imported contacts are visible to authorised tour planners.
7. Choose **Review SIMS matches** to compare that location's imported contacts
   with active SIMS profiles. A link is offered only when the first name, last
   name and complete phone number (primary or alternate) identify one active
   sevadar. A sevadar's home centre can differ from both the EOI source and
   the host tour. Filter for exact matches, select the ones you have reviewed,
   then confirm. Use **Needs review** to see the remaining imported contacts.
   A shared number alone, an ambiguous result, or a Sangat-only record cannot
   be confirmed here. An EOI without imported contact details stays on the
   roster if otherwise eligible; it won't appear in the contact review.
   The saved link lets authorised planners view the existing SIMS profile and
   its history. It does not move the person between centres, allocate seva,
   or change a saved placement. Recheck corrected contacts before confirming.
   Upgrade the API database to Alembic head (including
   `0155_tour_contact_links`) before releasing the matching UI.
8. When the plan is ready, the host's Tour Coordinator or a national tour
   planner opens **Allocations →
   Allocate seva to event**. Choose days inside the event’s start and end
   dates. Review each applicant, area, role and day before confirming. The action
   covers the event's saved allocations, not just the current table filters.
   The days you select determine the roster dates for eligible applicants.
   EOI date answers are for reference only: a day can be assigned even if the
   applicant marked it unavailable, left it unanswered, or was never asked
   about it. The preview explains any skipped days, such as when an area is
   full. Applying the same plan twice does not create duplicate assignments.

   The saved event roster includes visitors and guests even without a local profile.
   On every tour, an existing SIMS match can be planned and added to
   the event roster regardless of sevadar or person status. Doing so does not
   reactivate the profile or create operational seva for an inactive profile.
   For an active, eligible SIMS sevadar with a home or active placement at the host,
   an operational seva covering the date in the same sub-area and role is reused.
   When a confirmation creates new seva, consecutive dates for the same
   allocation share one record from the first through the last day. Gaps split
   the range, and the event roster still shows each confirmed day. An existing
   assignment in a different role is flagged for review.
   To change a published team, move the draft or remove it and allocate the
   same person to the new team. Open **Allocate seva to event** again and select
   the dates to change. When there is one planned destination, the preview
   lists the previous team. Choose **Save and replace previous team** to update
   the published roster for those days. SIMS preserves other dates and
   intentionally planned teams. Manually added Seva and records whose origin
   SIMS cannot prove remain available for separate review.
   No SIMS profile or centre membership is created. Applying the plan does not
   contact applicants. Back up the database and upgrade through
   `0159_tour_allocation_roles` before using role-aware event allocations.

**Review an area's allocations:** On **Allocation**, select its count in **Alloc.**
to open the list for that event and area. For an editable planned allocation,
choose **Remove** next to the person, then confirm. This frees one planned
place; it does not remove their other areas or cancel published event seva.
Live seva counts are read-only here.

**Review availability in Excel:** On the tour’s **Allocations** tab, download
and unzip the availability pack. **Master.xlsx** covers every reviewable saved
allocation for the event. Each area also has its own workbook; give an area
lead only their own file. A person allocated in two areas has one row in each.
SIMS uses a hidden allocation ID and version to match each returned row.

Set **Available for tour seva** to Yes or No to reconfirm that allocation.
A blank means the area lead has not yet answered; it does not mean No. The
separate editable date columns are based on the applicant’s EOI; a locked blank
means their form didn’t ask that date. Select **Upload changes**, choose a single
edited area workbook or the master, and preview the differences before confirming.
The editable **Comments** column after the dates holds up to 500 characters per
allocation. Add, edit, or clear a comment without changing availability. Confirmed
comments appear on the next download; internal planner notes stay out of the workbook.
Setting the overall answer or every date to No does not remove the allocation,
change its headcount, rewrite the EOI, or cancel event seva. Download a fresh
copy if SIMS reports that the workbook is stale. These files contain contact information:
keep them private. Download and upload require the host planning grant and
allocation export permission; the deployment's export step-up policy applies.

When upgrading from ranked tour placements, release the frontend and API
together and refresh any open planner tabs. Migration
`0153_tour_eoi_unranked` keeps both formerly ranked placements and removes
only the ranking. To roll back with saved placements, use the pre-upgrade
backup: the old ranks cannot be inferred from the new records.

| Tour host | Source EOIs |
| --- | --- |
| Melbourne | Melbourne, Adelaide, Tasmania, Darwin |
| Perth | Perth only |
| Sydney | All other configured sources, including Sydney Regional, Canberra and Brisbane |

**A host does not need a SIMS record for each visitor.** Select the available
guest directly in the host's allocation list. Adelaide uses a verified form:
if its verified participant has no corresponding SIMS record, Melbourne can
also plan from the source's initials and reference. Never create a placeholder
sevadar or link someone to a same-numbered record in the host centre. An
ambiguous match, an initials mismatch, or revoked access is not the same as
a missing interstate record and does not qualify.

A SIMS link is optional for a guest. On the event roster, national tour planners
can choose **Find match** next to an unmatched guest, search by name or SIMS ID,
and confirm the correct person without leaving the roster. Manual search includes
active sevadars in the guest's source area and the tour's host centre, not other
centres. The Sydney verified-ID exception does not widen guest search. Check independent
evidence before confirming: a shared name alone does not establish identity.
Matching links the guest’s history; it does not allocate seva. The host's
**Match guest records (optional)** tool on tour setup is still available for
reviewing guests together or undoing a manual link. Without
a link, SIMS attendance and seva history are unknown, not zero. The EOI feed
does not import guest phone numbers, emails or free-text answers. The planner's
contact upload above is separate from that feed. Switching off
the guest feed removes guests from the candidate list.

Saving an allocation creates a **planning draft**. Refreshing EOIs cannot
overwrite it. Review flagged drafts when someone withdraws or loses eligibility.
Only **Allocate seva to event** creates dated event assignments. Neither saving
nor confirming sends a message to a sevadar or writes back to the EOI service.

For national tour planners with allocation-report access, **Allocation** and
the **Allocation report** count saved tour placements against each Master Tour
demand row. Assigning, moving, or removing a placement changes **Allocated**,
**Variance**, and **Status**; it does not change **Required** or create a live
seva assignment. Ordinary events still count distinct active SIMS sevadars per
area. Report readers without tour-planning access see operational seva counts,
not the private tour planning figures.

The host needs outbound HTTPS (TCP 443) to the tour EOI host only, plus name
resolution for it. On firewalled Linux installations this is a one-time
infrastructure prerequisite: restrict the destination to the approved Tour EOI
host at the upstream firewall, then set `SIMS_ALLOW_TOUR_EOI_EGRESS=true` and
run `deploy/setup-host.sh firewall install`. The host-level rule permits TCP
443 from the backend IP; it cannot itself pin a hostname. Leave egress closed
on installations that do not use this integration. With no explicit host
policy the legacy rule (based on whether a deployment URL exists) is preserved.
Changing a SIMS setting never changes firewall rules.

Run a sync from the host:

```sh
simsctl tour-eoi-sync          # syncs only when enabled, configured and due
simsctl tour-eoi-sync --force  # syncs now if configured, regardless of schedule
```

The command runs `python -m app.cli tour-eoi-sync` in the running backend
container. Without `--force`, the backend decides whether a sync is due; when it
is not, the command prints one line saying why and exits 0. A sync that fails,
for example because the tour EOI host is unreachable, is recorded as a failed
run, shown on the page, and also exits 0. A scheduled check also prints one
skip line and exits 0 when the backend is stopped or when another `simsctl`
operation holds the operator lock; the next timer run tries again. The command
exits non-zero only for an unexpected error, or when `--force` is used with the
backend stopped or while another operation holds the lock.

A sync holds the operator lock while it runs, usually for a few seconds. An
operator command started during a sync fails with `another operation is
running`; rerun it, or set `SIMSCTL_LOCK_WAIT` to wait for the lock (section
9). A timer-run backup already waits up to 10 minutes.

The systemd timer calls the scheduled form every 15 minutes, with up to 60
seconds of random delay, and catches up after downtime. It can fire this often
because the backend decides when a sync is due. Install and enable it as root
from `/opt/sims`:

```sh
install -m 0644 deploy/systemd/sims-tour-eoi-sync.service /etc/systemd/system/
install -m 0644 deploy/systemd/sims-tour-eoi-sync.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now sims-tour-eoi-sync.timer
systemctl list-timers sims-tour-eoi-sync.timer
journalctl -u sims-tour-eoi-sync.service -n 20
```

Enable the timer, not the service: the service has no `[Install]` section and
runs only when the timer starts it. The backup units in `deploy/systemd/`
install the same way, but keep the backup timer disabled as described in
section 9.

To pause scheduled syncs, turn off scheduled refreshes in **Settings → Tour EOI feed**.
To disconnect, remove the saved key as well. The mirror keeps its last snapshot.
To decommission host access, also disable the timer, set the host egress policy
to false and reinstall the firewall rules.

## 11. Upgrade and rollback

For a reviewed application image update:

1. Record `simsctl status`, the current image IDs, application revision and the
   latest verified backup archive.
2. Set the reviewed image names and application revision in `.env`.
3. Run `simsctl update`. The command builds the declared images, creates a
   pre-migration backup, runs Alembic in the Compose `migrate` service and
   health-gated starts the full stack.
4. Test the canonical HTTPS route, login, a representative read and one
   approved write from a LAN client. Keep the verified archive and image IDs
   until the acceptance owner signs the result.

If migration fails, the backend remains stopped. Preserve the archive, journal
and redacted logs. Correct the image or migration input and rerun `simsctl
update`, or restore the verified archive with the previous backend image:

```sh
simsctl restore sims-backup-YYYYMMDDTHHMMSSZ-32HEX.zip
simsctl update
```

The second command verifies the restored state, runs a no-op or pending Alembic
upgrade as required, starts all Compose services and waits for health. If
restore or health checks fail, keep the services stopped and escalate as an
incident.

To stop the stack deliberately, use the host-only command:

```sh
deploy/setup-host.sh down
```
## 12. Incident handling

Treat any of these as an incident: an unexpected listener or IPv6 endpoint, a
canonical or mDNS address mismatch, a certificate or redirect failure, a failed
backup verification, an unknown journal phase, a blocked migration report, a
checksum mismatch, a source/destination path overlap, an exposed token or a
restore health failure.

1. Stop publication and further update or migration actions.
2. If data integrity is uncertain, stop backend writers and keep the last known
   good archive and rollback snapshot.
3. Do not edit SQLite files, operation journals, Caddy volumes or firewall chains by
   hand.
4. Capture timestamps, command names, exit status, image and database revisions,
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
     privilege replacement, update `.env` with mode `0600` and run the host-only
     ingress checks.
   - Tour EOI API key: ask the tour EOI operator to revoke it and issue a
     replacement; a national admin saves the replacement in **Settings → Tour EOI feed**.
6. Keep publication and service access closed until containment completes. Record
   the credential type, audit event, owner, UTC time and resulting revocation or
   rotation without recording the token value.
7. Restore only from a verified archive after owner approval. Re-run health,
   certificate, redirect, mDNS and LAN client tests before reopening service.

### Reading backend logs

Each backend log line starts with the time, the level and the source:

```text
2026-12-03T09:40:12.345+11:00 INFO sims.request: GET /api/v1/users/me 200 12ms
```

- Times use the zone that `SIMS_TZ` sets in `deploy/.env`, for example
  `Australia/Melbourne`, and always show the offset. Without `SIMS_TZ`, times are
  UTC.
- Each request writes one line: method, path, status and time taken. Query
  strings, headers and bodies are never written. A server error, a failed request
  or a request that takes 2 seconds or more is a `WARNING` line. `/health` writes a
  line only when it is slow or fails.
- At 200 open connections the backend answers 503 at once. That request gets no
  request log line. The only trace is a `WARNING` line from `uvicorn.error` with
  the text `Exceeded concurrency limit.`.
- `simsctl logs backend` shows the last 200 lines with secrets redacted. Use it for
  any output you share.
- For a time window, give `docker logs` times with their offset, for example
  `docker logs --since 2026-12-03T09:00:00+11:00 --until 2026-12-03T10:00:00+11:00 sims-production-backend-1`.
  Docker reads a time without an offset in the zone of the computer that runs the
  command. The container name is `<SIMS_COMPOSE_PROJECT>-backend-1`. This output is
  not redacted; review it before you share it.
- When the backend stops responding, run
  `docker kill -s USR1 sims-production-backend-1` before any restart. The backend
  keeps running and writes the stack of every thread to its log; read it with
  `docker logs --since 2m sims-production-backend-1`.
- `SIMS_LOG_LEVEL=DEBUG` adds detail. Use it only while you investigate, then set
  it back to `INFO`. After you change `SIMS_TZ` or `SIMS_LOG_LEVEL`, run
  `simsctl update`.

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

## 13. Operator acceptance record

Acceptance is based on runtime evidence from the actual Debian host and LAN
clients. Unit tests, Compose parsing and a macOS host check do not prove this
record. Capture evidence for:

- [ ] Debian host package and Docker/Compose versions.
- [ ] `deploy/setup-host.sh doctor` and firewall checks, with no IPv6 web listener
      or public route.
- [ ] `simsctl update` creates and verifies an encrypted backup, runs the
      Compose migration service, starts all four runtime services and waits for
      healthy Caddy, mDNS, frontend and backend containers.
- [ ] A disposable previous-head database migrates to the current Alembic head
      in the Compose `migrate` service. A forced migration failure leaves the
      backend stopped and preserves the verified backup.
- [ ] Backup verification, off-VM encrypted archive transfer, restore and
      rollback are rehearsed without exposing plaintext payloads or secrets.
- [ ] Staging and production DNS-01 certificate issuance use separate persistent
      Caddy storage modes. Monitor renewal and record certificate expiry.
- [ ] PfSense canonical DNS, client mDNS, legacy redirect and canonical HTTPS
      checks pass on macOS, iOS, Windows and Android.
- [ ] If tour EOI sync is configured: `simsctl tour-eoi-sync --force` records a
      successful run, the timer is active, and the upstream firewall limits
      backend HTTPS egress to the tour EOI host.

Record evidence outside Git in the centre's approved evidence store. Do not add
customer data, raw databases, passphrases, tokens or extracted backup payloads to
this repository.
