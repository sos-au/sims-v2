# Tour EOI and Event Allocation

Status: Active
Owner: Lead developer
Authority: `product-specs/21-tour-eoi-and-event-allocation.md`,
`decisions/024-tour-eoi-and-event-allocation.md`,
`product-specs/07-attendance-qr.md`, `11-data-import-migration.md`,
`09-rotation-roster.md`, `10-reports-exports.md`,
`decisions/028-retire-availability.md`
Approval evidence: User approved Plan 13 defaults with Spec 21, Decision 024 and
Spec 09 on 2026-08-02. Package 1 implementation starts with cycle-lifecycle
foundation; later capture, reconciliation, eligibility and allocation packages
remain gated by their own evidence.

## Package 1: Cycle and Source Capture

- Define recurring Master Tour cycle, EOI open/close, site scope, cut-off config.
- Define signed/manual bundle format + optional relay delivery. No Google creds in local SIMS.
- Idempotent source issuer/form/cycle/response revision handling.
- Ordered bundle limits, stale-sequence quarantine, signature/key-rotation checks, resumable chunk progress.
- Show source health, last capture, response count, hash, delivery failures.

## Package 2: Snapshot and Reconciliation

- Store immutable raw EOI rows + normalised search values.
- Reuse candidate/reconciliation primitives: card ID, external ID, name, email, mobile, random-value, cardless/interstate.
- Bulk-safe assignment to reviewed sevadars: preview, shared operation ID, per-row decisions, conflicts, retry, reversal.
- Freeze EOI and attendance snapshots independently. Eligibility pin barrier pairs their hashes. Late corrections supersede, need explicit rerun. Serialise in-flight EOI ingestion before final freeze. Pin subject-link and capability revisions for eligibility.

## Package 3: Eligibility and Capacity

- Version attendance criteria: dates, weekdays, sessions, hours, sources, confidence, provisional/unknown treatment.
- Explainable eligibility runs from frozen snapshot hashes.
- Define requirements: headcount, seva/role, skills, experience, qualifications, certificates/WWCC and prior tour seva. Retired availability is excluded.
- Show unmet capacity, conflicts, expiry, manual overrides before publication.

## Package 4: Allocation, Prashad and Artefacts

### Operating the Tour Coordinator role

In **Settings → User Management**, assign **Tour coordinator** to the user and
select each host centre they plan for. Select Melbourne, for example, to allocate
the Melbourne, Adelaide, Tasmania and Darwin EOIs for that tour. Do not grant a
separate role for each contributing centre. If two host tours are configured to
use the same SIMS centre, give them distinct host mappings before assigning a
coordinator.

A user with only this role lands on **Tour EOIs**. They can read the host's EOI
report and manage draft allocations for its events, including interstate and
guest applicants. The role does not grant access to the general sevadar directory,
feed configuration, manual refresh, or contact import and identity linking.
Additional roles granted to the same person keep their existing permissions.

### Planned artefacts

- Stage bounded allocation chunks under non-authoritative set, validate full
  manifest, then publish through one current-version CAS. Prior published set stays
  current until complete new set wins. Failed `DRAFT`/`STAGING`/`READY` set is
  `CANCELLED`. `SUPERSEDED` reserved for replaced published set.
- Excel review/export with stable cycle, snapshot, EOI, sevadar, allocation references.
- Validate workbook re-import: stale versions, duplicate rows, conflicts, partial failure. Workbook never authority.
- Add Prashad allocation/distribution against current published allocation set:
  positive quantity, approved unit, selected sevadar, one active row per version/
  sevadar, idempotent distribution and audited cancellation/correction/reversal.

## Package 5: Operations and QA

- Nightly manual bundle workflow default first. Relay optional.
- Test open-form updates, final freeze, duplicate/late bundles, source corrections, fuzzy matches, bulk assignment, attendance cut-offs, rollback.
- Test two-centre scope, interstate/cardless responses, random card values, certificate rules and retired-availability absence, plus approved cross-centre scope matrix.
- The Tour retirement cleanup path waits for Decision 028 `Accepted`, Spec 21
  `Approved` and AV-04-13 `RETIREMENT_ACTIVE`; it proves no availability input or report/export
  field is required by eligibility/capacity selectors. Non-availability Tour work
  may proceed under accepted Decision 024 and Spec 21 package gates. As of
  2026-08-05 cutover: `AV-04-13` is `RETIREMENT_ACTIVE`
  (`evidence/retirement/plan-24-availability-retirement-active.json`).
- Test Prashad stale/non-selected/cross-scope denial, quantity/unit validation,
  duplicate/concurrent distribution and preserved correction history.
- Capture independent QA evidence for reproducibility and published versions.
- Implement terminalisation + raw EOI retention: `SOURCE_DELETION_UNVERIFIED`, named legal
  holds, terminal +12-month normal purge, first-collection +24-month absolute local
  limit, source/staging/quarantine/cache/export/backup key destruction and redacted
  audit survival. Test every boundary before exit.

## Exit Criteria

Tour management completes one full cycle, capture to published allocation and
Prashad distribution, using only SIMS as operational authority: frozen inputs,
explainable matches, reproducible cut-offs, capacity evidence, versioned outputs, no
external error recordkeeping.

## Red Evidence, Commands and Handoff

- Red evidence: Google Form/Excel still current operational authorities. No signed bundle, frozen EOI/attendance pair or reproducible allocation run yet.
- Required evidence: source sequence/hash report, signature verification, freeze epoch, reconciliation decisions, bulk-operation outcomes, eligibility input hashes, capacity checks, allocation version, rollback/export comparison.
- Required files: tour/source/snapshot/eligibility/allocation/Prashad migrations,
  bundle manifest/signature policy, import mapping, criteria definitions, workbook
  contract, fixtures, QA report, operator runbook. This draft authorises no
  implementation.

## Recovery

Reject stale/unsigned bundles. Freeze uses heartbeat/fence. Expiry lets new worker
resume, stale worker cannot commit. Before final publish CAS, prior version stays
current, so cancel failed draft without repointing. After successful publication,
correction creates successor version. Never repoint to terminal `SUPERSEDED`, reopen
cancelled/abandoned cycle or mutate frozen evidence. Prashad recovery preserves prior
distribution/correction rows and rejects replay against stale allocation version.
