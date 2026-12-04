# Decision 013: UTC Time and Server PDF Provenance

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Security, QA, Product
Approval evidence: Direction approved 2026-07-29; renderer, policy, snapshot
and redaction decisions remain deferred implementation decisions, not blockers
for foundational development.
Related: Decisions 011, 018 and 021

## Decision Requested

Make attendance/audit time unambiguous and make generated profile sheets and
cards canonical, reproducible and auditable.

## Proposed Direction

- Store every instant as a timezone-aware UTC instant in application and persistence
  contracts. Store centre-local business date separately where reporting needs it.
- Reject or normalise naive API datetime input at the boundary; never infer a
  timezone from the browser silently.
- Generate profile sheets and ID cards on the server from versioned templates and
  approved fonts/assets.
- Renderer, font, font-colour, background-colour and layout settings are held in
  versioned template/theme configuration. Development may use a pinned `dev-v1`
  bundle; production visual settings are finalised later. Clients cannot submit
  arbitrary rendering settings.
- Record actor, timezone-aware UTC `generated_at` timestamp, immutable effective
  centre/timezone/locale context ID/version/hash, template version, effective data
  snapshot identifier/hash, output checksum, and resulting file ID when an artefact
  is persisted.
- Classify each generated document/output type through approved policy as `RECORD`
  or `TRANSIENT`. Default profile-sheet and ID-card outputs to `RECORD`; default
  ad-hoc reports/exports to `TRANSIENT`. Types outside those defaults use bounded
  `TRANSIENT` handling until explicitly classified; no omission may create
  indefinite retention. Persisted artefacts must carry `retention_expires_at` as a
  timezone-aware UTC timestamp with `+00:00`; its value comes from an approved
  retention schedule, not an unbounded fallback, and must satisfy
  `generated_at < retention_expires_at <= generated_at + approved retention_ttl`.
- Store `RECORD` generated output as an immutable file artefact subject to access,
  retention and legal-hold policy. `TRANSIENT` reports/exports should stream where
  practical or use a short-lived artefact and expiring link.
- For persisted output, when regenerated, create a new revision linked to its
  predecessor; never overwrite an existing artefact. Persisted `TRANSIENT` output
  follows the same lineage while retained. Streamed output has no file revision;
  its reprint creates a new logical generation only.
  Mark superseded artefacts for bounded, idempotent cleanup only after retention
  expiry, legal-hold checks and audit or lifecycle requirements permit deletion.
  Cleanup covers local `uploads`/`media` and hosted object storage, while preserving
  required metadata and audit evidence.
- Allow centre admins to choose among centrally approved policies per document/output
  type, including persistence mode and retention class/TTL. Centre configuration
  must not weaken legal, audit, access or security minimums. No-overwrite,
  predecessor linkage and supersession semantics remain system-defined. If no
  centre policy exists and an approved retention schedule covers the type, use the
  defaults above; otherwise fail closed to bounded `TRANSIENT` handling.
- Streaming is permitted only for `TRANSIENT` output. `RECORD` output must be
  persisted as an immutable artefact with an approved expiry/disposition rule.
- Centre-admin policy changes require an explicit centre-scoped permission, named
  document/output type, bounded policy value and audit event. They cannot affect
  another centre or bypass template, access, legal-hold or retention controls.
- Every approved retention class must resolve to an explicit expiry/disposition rule
  before implementation. Missing retention schedule/configuration fails closed to
  bounded `TRANSIENT` handling; no default or centre policy may mean indefinite
  retention.
- A `TRANSIENT` output may be persisted only when its approved TTL produces an
  explicit timezone-aware UTC `retention_expires_at`; without that TTL it must
  stream and have no stored file artefact. Stream-mode output carries a bounded
  timezone-aware UTC `stream_expires_at` from mandatory approved `stream_ttl` measured
  from `generated_at`, satisfying `generated_at < stream_expires_at <= generated_at
  + stream_ttl`; it cannot be replayed after expiry. If no approved `stream_ttl`
  exists, generation is rejected rather than producing an unbounded stream.
- Output checksum is SHA-256 over exact rendered bytes, including streamed response
  bytes. Failed generations have no output checksum.
- Immutability, no-overwrite, predecessor linkage and legal-hold precedence are
  fixed controls, not centre-configurable options.
- This policy covers generated artefacts, not uploaded source documents or canonical
  media. Those follow their own document/media retention and replacement rules.
- Support field redaction/visibility at template policy level, not ad-hoc client
  code.

## Current Evidence

Current models use naive `datetime.utcnow()` defaults and some route/service code
does the same. Existing report planning mentions PDF output but does not yet define
canonical generation provenance, output classification or lifecycle cleanup for
generated artefacts.

## Deferred Decisions

- PDF rendering engine and supported production font/theme bundle. Development
  can proceed with one pinned renderer and `dev-v1` font/theme bundle; production
  byte-stability claims wait for this choice.
- Policy matrix, retention classes/TTLs and defaults for each profile-sheet, card,
  document, report and export type. Development uses explicit bounded test policy;
  persisted production output requires an approved TTL and disposition rule.
- Centre-admin policy choices within centrally approved retention, access and
  legal-hold bounds. The service contract can progress before the final admin UI
  option set is approved.
- Snapshot representation. Recommended baseline is both a queryable revision ID
  and a SHA-256 hash over deterministic canonical JSON, with the serialisation
  algorithm/version recorded. Final field names and snapshot lifecycle remain
  deferred.
- Redaction rules for each role and document/template type. Field-shaping
  interfaces and deny-by-default behaviour can progress before the complete matrix.

## Acceptance Evidence

- Database round-trips preserve the instant and normalise stored timestamps to
  timezone-aware UTC with an explicit `+00:00` offset.
- DST and cross-centre tests preserve the same instant and correct business date.
- Identical input/template/assets produce byte-stable or equivalently checksummed
  output under documented renderer constraints.
- Development output records the pinned renderer, font/theme bundle and bounded
  test policy used; final production values are required before release approval.
- Generation audit evidence identifies actor, timezone-aware UTC `generated_at`,
  centre/timezone context, template, data state, policy classification, retention
  class/policy version and artefact when persisted.
- Policy tests prove `RECORD` outputs are immutable, `TRANSIENT` outputs expire,
  missing policy uses the safe default, and centre configuration cannot weaken
  approved minimums.
- Supersession tests prove regenerated outputs do not overwrite predecessors;
  lifecycle tests cover every expired transient or `RECORD` artefact, including
  superseded output. Cleanup is bounded, idempotent, hold-aware and leaves no
  expired untracked blob in local or hosted storage while preserving held metadata
  and audit evidence.
- Stream tests prove `stream_expires_at` is within the approved maximum from
  `generated_at`, successful streamed output has a checksum, and expired streams
  cannot be replayed.

## Amendment 2026-11-09: Display of Dates and Times

Owner decision, 2026-11-09. Storage stays as above: every instant is stored in UTC,
and centre-local business dates are stored where reporting needs them. This
amendment sets how people see dates and times, app-wide.

1. Time zone: every date and time on every screen and in every export uses the
   database centre's time zone. Never the selected or home centre's zone, the
   browser's zone or UTC. Server "today" is the database centre's day. Dashboard
   months count by the stored local business day. A calendar date (a date with no
   time) is never shifted by a zone.
2. Format: written month in Australian English, never numeric. A fixed English month
   table is used on the server and in the browser ("Sep", not the "Sept" some
   browsers give), so screens and exports always match:
   - date: "02 Aug 2026"; long date in documents: "2 August 2026";
   - screens and PDFs: "02 Aug 2026, 02:14 pm";
   - exports: "02 Aug 2026 02:14 pm" (no comma, so spreadsheets read one cell).
3. Exports: no UTC ISO stamp appears in any export a person reads. The header has a
   readable `# Generated` line in the database centre's time and a `# Filters` line
   that names the filters in plain words (names, not IDs; dates in the export format;
   Yes or No). File names that held a UTC stamp use a local sortable stamp such as
   `2026-10-12_1414`. Code values in rows use plain words.
4. Machine data stays ISO/UTC: API JSON, the audit JSON export and its frozen filter
   record, the profile ZIP manifest, the hosted-guest handoff JSON and `X-*` headers.
5. Input: forms keep the zone the server reads submitted times in. Server write rules
   (submitted local times, business day) do not change. In a single-state deployment
   this is the same zone as the display zone.

Evidence: `test_display_time.py`, `test_filter_description.py`, the export tests and
the frontend date tests in `apps/frontend/src/lib`.

## Amendment Log

| Date | Change | Source |
|---|---|---|
| 2026-11-09 | Added the amendment "Display of Dates and Times": database centre time zone and written-month format with fixed month tables on every screen and export, readable `# Generated` and `# Filters` export lines, and machine data kept ISO/UTC. [Decision 040](040-canonical-card-id-and-card-lifecycle.md) points here. | Owner rulings 50-53 and 58, 2026-11-09. |
