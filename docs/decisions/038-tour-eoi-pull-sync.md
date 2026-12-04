# Decision 038: Pull tour EOIs from the tour EOI system

Status: Accepted
Date: 2026-10-18
Owner: Lead developer
Approvers: Product, Tour Management, Security
Amends: [Decision 024](024-tour-eoi-and-event-allocation.md) — the clause
"Local SIMS operator drops bundle into import inbox during nightly window; no
Google credentials or direct internet dependency in LAN application", for the
tour EOI integration API only.
Related: [Decision 014](014-local-offline-and-sso-boundaries.md),
[Decision 015](015-lan-https-and-card-url-compatibility.md)
Approval evidence: directed by the owner on 2026-10-18, when replacing v2's EOI
screen with the SIMS v1 Tour EOIs page and having v2 pull EOIs from the tour EOI
service on a schedule and on demand, as v1 does. Sign-off from the named
approvers is not separately recorded and remains outstanding.

## Decision Requested

Settle whether the LAN application may fetch tour expressions of interest
directly from the tour EOI system, rather than only through the signed bundle
import that Decision 024 made the sole intake path.

## Problem

Master Tour EOIs are no longer collected in a Google Form. They are collected
in the tour EOI system, which publishes a read-only integration API (contract
v1). One request returns the whole current snapshot for a location:

```text
GET {TOUR_EOI_API_URL}/api/integrations/v1/submissions?location=<location>
Authorization: Bearer teoi_...
```

Each item carries the submission and form ids, the reference the sevadar
entered (their legacy SIMS id), their initials, whether their access is
active, submission and update times, availability and unavailable dates.
Newer feeds add the form's questions and each submission's answers. The feed
carries no names, email addresses or phone numbers.

SIMS v1 already pulls this feed on a schedule and from a **Refresh now**
button, and coordinators use its Tour EOIs page in production. The owner has
directed that v2 replace its own EOI screen with that page, exactly. The page
is only useful while its mirror is current.

Decision 024 forbids a direct internet dependency in the LAN application and
expects a relay to deliver signed bundles that an operator drops into an
import inbox. Neither the relay nor the signing keys exist for the tour EOI
system, and a nightly hand step would leave the mirror up to a day behind what
v1 shows today.

## Decision

The LAN application may make one kind of outbound call: a read-only HTTPS
`GET` to the tour EOI integration API's submissions endpoint, for the one
configured location.

- **One endpoint, one location.** The URL comes from `TOUR_EOI_API_URL` and the
  location from `TOUR_EOI_LOCATION` (default `melbourne`). Submissions are
  mirrored into the centre whose code is `TOUR_EOI_CENTRE_CODE` (default
  `MEL`).
- **Read-only.** SIMS never writes to the tour EOI system, and SIMS users never
  edit the mirror.
- **API-key authentication.** The tour EOI operator issues a per-location
  `teoi_` key. It lives in `deploy/.env` at mode `0600`, is never logged, and is
  scrubbed from every stored or displayed error. Errors are fixed messages that
  carry no request detail.
- **Bounded transport.** HTTPS is required; plain HTTP is accepted only for
  `localhost` in development. Redirects are refused. Each request has a timeout,
  each run has an overall deadline, and responses over 20 MiB are rejected. The
  whole snapshot is parsed strictly before anything is written.
- **Mirror, not source of truth.** A successful run brings the mirror of
  submissions, answers and questions into line with the snapshot in one
  transaction and records a run row. If a snapshot would remove more than a
  fifth of an established mirror at once, the run keeps those rows and records
  a warning instead of removing them.
- **Failure keeps the last mirror.** A failed, timed-out or malformed fetch
  changes no mirrored rows. The page shows when the last successful sync ran
  and why the last attempt failed.
- **Scheduling.** A systemd timer runs `simsctl tour-eoi-sync` every 15
  minutes. The backend decides whether a sync is due: scheduling is enabled,
  the integration is configured, and the configured interval has passed since
  the last success, with a shorter backoff after failures. There is no
  in-process scheduler. Users with `tour_eoi.sync` may refresh on demand,
  subject to a 60-second cooldown, and each manual run is audited as
  `tour_eoi.sync_manual`. One run lock, shared by the API and the
  `tour-eoi-sync` command, prevents overlapping runs: a lock file beside the
  database that only one process can hold. A refresh while a run is in
  progress is refused.
- **Off by default.** With the URL or key empty, or malformed, the integration
  reads as not configured and no call is made.
- **No other internet dependency.** No other host is contacted by the
  application at runtime. When the tour EOI host is unreachable, the rest of
  SIMS keeps working on the LAN and only the mirror's freshness suffers.

Everything else in Decision 024 stands. Its signed-bundle tour module, tables,
migrations and `tour.read`/`tour.manage` permissions remain as they are. The
rejection of direct Google integration in every LAN instance also stands: this
record admits the tour EOI integration API only.

Operator steps are in the [deployment runbook](../../deploy/README.md).

## Consequences

- The production host needs outbound HTTPS to one host, plus name resolution
  for it. When `SIMS_TOUR_EOI_API_URL` is set, `deploy/setup-host.sh firewall
  install` permits the backend container's TCP 443 egress. The host firewall
  cannot pin that rule to a host name, so the centre's upstream firewall must
  restrict the destination to the tour EOI host.
- A credential now lives on the LAN host. If it leaks, it exposes read access
  to that location's EOI feed until the tour EOI operator revokes it. Rotation
  is a manual exchange with that operator.
- The mirror is as current as its last successful run: by default within three
  hours, or sooner on manual refresh. It is not live.
- The tour EOI system is the source of truth for EOI submissions. SIMS holds a
  read-only mirror and derives its views from it.
- v2 holds two EOI models side by side: Decision 024's signed-bundle tables and
  this mirror. The Tour EOIs page reads only the mirror.

## Alternatives Considered

- **Keep bundle import as the only path.** Rejected. It needs a signing relay
  and a nightly operator step that do not exist for the tour EOI system, it
  leaves the mirror up to a day stale, and it loses parity with v1.
- **Have the tour EOI system push to SIMS.** Rejected. A push requires the LAN
  application to accept inbound connections from the Internet, which the
  deployment boundary forbids.
- **Pull through a hosted relay that emits signed bundles.** Deferred, not
  rejected. It removes the LAN credential and egress at the cost of running
  another service. It could replace the direct call later without changing the
  page.
- **Run the scheduler inside the backend, as v1 does.** Rejected for v2. The
  backend has no background worker. A systemd timer keeps the schedule visible
  to the operator, and because due-ness is computed from the run history, the
  timer can fire often without causing extra syncs.

## Migration Impact

- New tables `tour_eoi_submission`, `tour_eoi_question` and
  `tour_eoi_sync_run`, and new permissions `tour_eoi.read` and `tour_eoi.sync`,
  in one Alembic migration. Existing data is untouched, and no Decision 024
  table or migration changes.
- Deployment gains six optional `SIMS_TOUR_EOI_*` keys. An existing `.env`
  without them keeps working, with the integration off. Enabling it means
  setting the keys, running `simsctl update`, rerunning the firewall install
  and enabling the `sims-tour-eoi-sync.timer` unit.

## Open Questions

- Should the host firewall pin backend egress to the tour EOI host's addresses,
  given that a hosted service's addresses can change without notice? Not
  decided. The upstream firewall carries that restriction for now.
- One SIMS instance mirrors one location. Serving several centres would need a
  further decision.
- Decision 024's purge schedule for raw EOI data is not applied to the mirror.
  The mirror drops a submission when the tour EOI system stops returning it.
- Whether Decision 024's signed-bundle EOI tables should be retired now that
  the mirror is the live EOI source.

## Status of Implementation

In progress on branch `feat/tour-eoi-sevadar-list`: mirror tables, sync,
`python -m app.cli tour-eoi-sync`, the Tour EOIs routes and page,
`simsctl tour-eoi-sync`, the systemd timer and the conditional firewall egress
rule. Unmerged at the time of acceptance.

## Implementation extension: national allocation planning (2026-11-22)

For the requested national planning workflow the same read-only integration
can now fetch a configured set of sources. The whole set is validated before
commit; a failed source does not partially update the national mirror.
The legacy single-source configuration and verified-only API remain supported.
An explicitly authorised credential and opt-in select a separate upstream
endpoint that includes guest names for manual identity review. Guest contact
details and free-text answers are not part of that contract. No guest is
matched automatically. Linking a guest to SIMS is optional, not a prerequisite
for a draft allocation. The draft refers to the EOI submission itself. Likewise,
an interstate participant verified by the source form does not need a sevadar
profile in the host database. This does not create a SIMS identity or a seva
assignment and does not bypass ambiguous or conflicting identity evidence.

SIMS owns manual identity decisions and draft tour allocations; neither changes
the original EOI. The extra endpoint, access requirements, host routing and
deployment sequence are documented in the [national allocation runbook](../../deploy/README.md#enable-national-tour-allocation).
This does not implement freeze, publication or Prashad distribution.

## Implementation extension: national administrator feed settings (2026-11-27)

National-scope administrators now manage the source, write-only API key,
location mappings, guest access toggle and schedule in SIMS Settings. Existing
deployment values are compatibility defaults only until the first save. The
backend remains the only feed client. Both manual refresh and the scheduled
worker resolve the persisted configuration; the API never returns the saved
credential. This does not extend access to EOI records or allow SIMS users to
grant themselves access at the upstream service. Host egress, scheduling
infrastructure and key recovery remain operator responsibilities; see the
[runbook](../../deploy/README.md#10-tour-eoi-sync).
