# Data Import, Migration and Reconciliation

Status: Approved
Approval evidence: User approved Spec 11 on 2026-08-01 under Decision 019; current defaults remain in force pending implementation evidence.
Primary scope label: migration
Target phase: Before legacy retirement
Retirement dependency: Decision 028 and Plan 24 govern availability inventory,
quarantine, archive controls and cleanup. Availability cleanup requires AV-01-02 and
AV-01-12 `RETIREMENT_ACTIVE`; existing approved migration contract stays in force
until then.

## Outcome

Legacy data reaches v2 without silent loss, duplicate creation, broken
relationships or unreviewed identity decisions. Rehearsals are repeatable and
cut-over has a measured rollback path.

## Implementation Status

- Implemented today: a controlled, per-centre migration CLI with explicit source
  database, source media and run paths; immutable source snapshots; disposable
  rehearsals; comparison and sealed evidence reports; and an explicit
  `publish-check` that writes an approval receipt without promoting the target.
  The commands are exposed as `python -m app.legacy_migration`.
- Implemented today: migration validation keeps source and destination paths
  explicit and separate, and the migration runner is not invoked by application
  startup or deployment.
- Specified but not implemented: in-SIMS EOI staging, complete bulk
  reconciliation, snapshot freeze, cross-source identity review and full
  rollback evidence.
- Required before release: runtime evidence for each centre, including inventory,
  rehearsal, reconciliation, owner approval, publication and rollback/recovery.
  Unchecked acceptance items below remain claims until that evidence exists.
- Known gap: current imports can still depend on external correction/error-file
  workflows and are not yet a single authoritative reconciliation queue.

## Scope

- Legacy extraction and immutable staging.
- Lookup/centre/value mapping.
- Exhaustive legacy `Codes`-value mapping to canonical enum/reference values through
  one versioned, reviewed static CSV/JSON artefact usable by migration and reference
  fixture seeds.
- Person duplicate candidate generation and review.
- Family, sevadar, seva, attendance, waitlist, document, card and QR mapping.
- Dry-run, publish, reconciliation and exception reports.
- Existing scripts consolidated behind a versioned migration runner.
- Attendance bulk import retained through staging/reconciliation; Tour EOI import is
  retained where Product enables that workflow. Both use SIMS review queues before
  publication, not direct writes.
- External attendance intake staging with immutable raw rows, source references,
  normalised search fields, candidate suggestions and reconciliation decisions.
- External Tour EOI staging with source snapshots, response revisions, cardless/
  random-ID handling and reviewed reconciliation before eligibility or allocation.
- Guided data-entry duplicate prompts, fuzzy lookup and explicit "not a match"
  confirmation.
- Temporary attendance subjects and card assignments before permanent identity
  attachment.
- Orphaned attendance linking and reconciliation against sevadar/member history.
- Active-card QR preservation and reviewed relinking to surviving profiles.
- Per-centre row-count and checksum reconciliation report.
- Exact preservation of Sangat IDs, Sevadar IDs, state-prefixed card IDs and
  source file/document aliases.

## Invariants

- Source IDs remain traceable to target IDs.
- Ambiguous records are quarantined, never guessed.
- Runs are idempotent or explicitly versioned; rerun cannot duplicate data.
- Each source row has a stable issuer/namespace, row key, revision and content
  hash; corrected rows supersede prior revisions explicitly.
- Counts, relationships, date ranges and checksums reconcile before cut-over.
- Fuzzy matching proposes candidates but never silently merges or rewrites IDs.
- Attendance without a permanent or temporary attendance subject is quarantined
  with source evidence; a temporary subject is a valid reviewed staging target.
- Attendance with a temporary card is attached to a provisional subject, not a
  fabricated permanent sevadar, until reviewed.
- Active QR/card links cannot be discarded without an explicit retirement or
  reassignment decision.
- Legacy numeric/card values are stored as strings with source namespace and are
  never regenerated from current centre state.
- Migration credentials cannot be used by request/worker runtime.
- Customer data and raw databases remain outside Git and agent context.
- Every observed legacy code has exactly one mapped, quarantined or explicitly
  retired outcome. Unknown/unmapped values fail the affected row into review; no
  default or nearest-value guess.
- Migration and fixture seeds consume the same mapping artefact and schema version;
  neither keeps a second hand-written mapping table.

## Acceptance

- [ ] Source inventory report is complete.
- [ ] Controlled v1-to-v2 migration runner covers reviewed existing scripts, command
  inputs, source manifests, dry-run, publish, rollback/recovery and operator
  approval. Unreviewed scripts cannot be release migration tooling.
- [ ] Distinct-value inventory proves exhaustive code coverage. Mapping artefact has
  stable source/canonical keys, schema version, provenance digest and named owner.
- [ ] Unknown, duplicate-source and invalid-target mapping tests fail closed; fixture
  seed and migration resolve identical sample values through the same artefact.
- [ ] Duplicate candidate report has centre owner sign-off.
- [ ] Data-entry duplicate prompts cover name, phone, email, legacy ID and family
  context with explainable candidate reasons.
- [ ] Orphaned attendance report has reviewed link, quarantine and unresolved
  outcomes.
- [ ] Historical external attendance rows can be reviewed and resolved entirely
  inside SIMS; error CSV is optional output only.
- [ ] Match candidates show explainable signals, score, algorithm version and
  competing candidates.
- [ ] Any bulk acceptance threshold is versioned, calibrated against labelled
  outcomes and blocked when competing candidates are too close.
- [ ] Temporary-card records reconcile to permanent identities without dropping
  source, attendance, card or decision history.
- [ ] Historical attendance reconciliation supports exact-row bulk assignment to a
  reviewed target with preview, shared operation ID, per-row decisions, conflicts,
  retry safety and reversible audit history.
- [ ] Rows with no form or unresolved identity remain queryable as provisional or
  quarantined records; no permanent identity is forced to clear a queue.
- [ ] Re-importing the same source row is idempotent, while a corrected revision
  links to and supersedes its predecessor without duplicating attendance.
- [ ] Source deduplication includes organisation/site, issuer, stable logical
  row/event key and correlation; matching a gate event attaches evidence rather
  than publishing duplicate attendance.
- [ ] Dry-run output contains counts, checksums, unresolved references and skips.
- [ ] Reconciliation report records v1/v2 row counts and checksums per centre for
  members, families, sevadars, attendance, documents, cards and QR links.
- [ ] Every active legacy QR code resolves to the correct surviving profile or is
  explicitly retired with evidence.
- [ ] Identifier reconciliation reports source value, target UUID, display alias,
  card code, collision state and migration provenance.
- [ ] Representative full-data rehearsal completes within bounded resources.
- [ ] Forward migration and approved rollback/recovery are tested.
- [ ] Cut-over runbook includes freeze, backup, restore and decision points.

## Plan

1. Catalogue every v1 app/table/export and ownership.
2. Create staging schema, source manifest and per-centre checksum format.
3. Build reviewed versioned static CSV/JSON code mapping; make migration and fixture
   seeding validate and consume it unchanged.
4. Implement deterministic mapping and duplicate candidate/review outputs.
5. Add fuzzy lookup for operator entry without automatic merge.
6. Add in-SIMS intake reconciliation workspace and durable decision history.
7. Add temporary attendance subject/card assignment and promotion/linking.
8. Reconcile orphaned attendance and active QR/card links.
9. Consolidate import scripts into bounded commands.
10. Rehearse on disposable databases and produce comparison reports.
11. Obtain product/data owner sign-off and preserve final evidence.
