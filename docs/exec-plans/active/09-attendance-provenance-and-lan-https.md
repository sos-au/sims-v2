# Attendance Provenance, LAN HTTPS and Local Recovery

Status: Approved
Owner: Lead developer
Authority: `product-specs/07-attendance-qr.md`,
`13-local-deployment-offline.md`, `17-qr-compatibility-security.md`,
`decisions/002-database-and-local-deployment.md`,
`decisions/015-lan-https-and-card-url-compatibility.md`,
`decisions/016-attendance-provenance-and-retrospective-entry.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/022-attendance-intake-reconciliation-and-temporary-cards.md`

Approval evidence: User approved Plan 09 on 2026-08-01 with Specs 07 and 13,
Decision 002 and Decision 022; current defaults remain in force pending package
implementation evidence.

Approval gates apply per package: Packages 1/2 need Specs 07 and Decisions 016/017/
022; Package 3 needs Specs 13/17 and Decision 015; Package 4 needs Spec 13 and
Decision 002 ratification. Product, Attendance Operations, Security, QA, Platform and
Architecture approve only where their package authority requires. Approved status
authorises implementation of packages whose dependency handoffs are complete; it
does not waive those handoffs.

## Package 1: Attendance Provenance

- Add capture-method, card/token, import-batch, manual-reason contracts.
- Split event time from recorded time. Normalise both to UTC.
- Server paths assign `CARD_SCAN`, `MANUAL_ENTRY`, `IMPORT`. Distinguish confirmed provenance from provisional temporary-card subject evidence.
- Add configurable role/centre retrospective windows and permissions.
- Add operator/service reports for manual-entry concentration and review.
- Own reusable versioned attendance-criteria selector from Spec 07: explicit base
  cohort, zero counts, day/session/duration unit, centre-local window, provenance,
  correction/reversal and frozen input revision. First red:
  `uv run --env-file .env.test pytest app/tests/test_attendance_criteria.py -q`.
- Consume Plan 07 attendance-intake, reconciliation, temporary-subject/card schema and services unchanged. Add provenance/LAN integration only. No competing migrations or state machine. External error CSV stays export-only.

## Package 2: Legacy Classification

- Inventory timestamp precision and existing source fields. Neither definitive proof.
- Classify rows with confidence and evidence.
- Keep ambiguous historical provenance as `UNKNOWN`. Route to review.
- Reconcile card/token, sevadar, import-batch links.
- Reconcile intake rows against temporary subjects and permanent sevadars. Delete no source values, no unresolved history.

## Package 3: LAN HTTPS

- Adopt registered-domain split DNS with automated DNS-01 for server and laptop profiles. Manual internal-CA install out of scope.
- Define canonical HTTPS origin, reverse proxy, renewal process.
- Keep legacy HTTP hostname resolution during migration.
- Redirect old card URLs. No change to path, query, opaque token.
- Legacy HTTP listener redirect-only: serves no authenticated/profile content, creates/stores no session credentials, forwards only opaque legacy token in `Location`. Fails closed if canonical HTTPS unreachable. Apply configured issuance cutoff. Preserve active HTTPS tokens. Keep redirects until approved bridge retirement/reprint mapping exists. Test trust, renewal, rollback on supported devices.
- Test old/new URLs, QR scanners, trusted certificates, expiry, renewal, rollback on supported devices.

## Package 4: Local Backup and National Transfer

- Add bounded operator command for transactionally consistent SQLite backup; never
  copy live main file without snapshot/quiesce + WAL handling.
- Restrict command to approved privileged backup operator, require TOTP step-up and
  audit authorisation/success/denial/failure without database content, plaintext
  paths, credentials or encryption keys.
- Laptop profile packages backup + centre/time/app/schema/size/digest manifest into
  encrypted transfer folder for manual national-team transfer. Record receipt,
  failed/missing cadence and verified national restore.
- Stream directly to encrypted destination or use encrypted temporary storage whose
  key is destroyed and artefact removed after success, failure or interruption.
- Before implementation, Product/Platform/Security approve transfer channel,
  encryption/key custody, cadence/RPO, retention and restore ownership.
- Server profile keeps separate daily server backup, but must prove SQLite/WAL
  consistency and scheduled restore on supported target.
- No cloud backup/sync dependency in this package; hosted continuity stays deferred.

Review detail from 2026-07-30: preserve the simple v1 mental model of a database
plus media folder, but make SIMS generate and verify it. Suggested packaged data
root shape is `database/`, `media/`, `logs/`, `run` and `backups/` under one
stable OS data directory outside the replaceable app package. The backup action
creates a temporary staging bundle, writes a consistent SQLite snapshot using
SQLite online backup or an equivalent tested snapshot method, copies database-
referenced media, writes `manifest.json` and `checksums.sha256`, verifies
integrity, then publishes only an encrypted archive/destination for any export or
handover. An unencrypted completed folder is allowed only as a local, owner-only
restore staging point that is not transferred. Operators must not copy only
`sims.sqlite3` while the app is running; WAL state and media consistency are
handled by the command.

## Exit Criteria

Attendance provenance supports security and operational controls without timestamp
heuristics. Existing HTTP card links keep working through trusted HTTPS deployment,
no reprinting. Laptop centres can send verified encrypted SQLite backups manually to
national team; server centres prove daily backup restore.
Plan 21/22 consumer handoff additionally requires attendance-criteria API/service
revision, source-owner tests and golden selector fixture accepted; consumers must not
reimplement count/window logic.

## Red Evidence, Commands and Handoff

- Red evidence: current attendance rows do not prove complete provenance. Local HTTP/
  HTTPS migration, cross-centre policy and consistent encrypted backup/restore
  evidence incomplete.
- Required evidence: source/subject state matrix, migration counts, event/hash
  reconciliation, two-centre tests, old/new URL browser/scanner tests, certificate
  renewal/expiry, laptop transfer receipt/digest, national restore, server daily-
  backup restore and rollback runbook.
- Required files: attendance/source migrations, token/URL policy, reverse-proxy
  configuration, certificate automation, backup command/manifest, transfer/restore
   runbook, test fixtures, scan reports, handoff checklist. Implementation is
   authorised for approved packages with complete dependency handoffs; no package
   may bypass its stated approval, scope or evidence gate.

## Recovery

Pause ingestion or URL migration on failed freeze/certificate checks. Retain prior
attendance/source snapshots and HTTP compatibility path. Failed backup never replaces
last verified national/server restore point. Freeze writes before restore or reconcile
every later write; verify manifest/digest/schema/counts, then rerun independent QA.
