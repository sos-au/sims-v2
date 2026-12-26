# Decision Records

Decision records = choices constrain future work. Material change to accepted decision need new record or explicit supersession. Draft not authorise code.

Questions in product notes stay questions until answered. Proposed direction ≠ accepted decision, even if in plan.

## Decision Records

- [`001-local-provider-neutral-identity.md`](001-local-provider-neutral-identity.md)
- [`002-database-and-local-deployment.md`](002-database-and-local-deployment.md)
- [`003-v1-parity-and-v2-enhancements.md`](003-v1-parity-and-v2-enhancements.md)
- [`004-development-fixture-data.md`](004-development-fixture-data.md)
- [`005-user-facing-identifiers.md`](005-user-facing-identifiers.md)
- [`006-qr-token-compatibility.md`](006-qr-token-compatibility.md)
- [`007-python-uv-runtime.md`](007-python-uv-runtime.md)
- [`008-desktop-packaging-release-trains.md`](008-desktop-packaging-release-trains.md)
- [`009-repository-topology.md`](009-repository-topology.md)
- [`010-photo-capture-and-normalisation.md`](010-photo-capture-and-normalisation.md)
- [`011-media-storage-and-headshot-contract.md`](011-media-storage-and-headshot-contract.md)
- [`012-centre-topology-and-gated-check-in.md`](012-centre-topology-and-gated-check-in.md)
- [`013-utc-time-and-server-pdf-provenance.md`](013-utc-time-and-server-pdf-provenance.md)
- [`014-local-offline-and-sso-boundaries.md`](014-local-offline-and-sso-boundaries.md)
- [`015-lan-https-and-card-url-compatibility.md`](015-lan-https-and-card-url-compatibility.md)
- [`016-attendance-provenance-and-retrospective-entry.md`](016-attendance-provenance-and-retrospective-entry.md)
- [`017-site-scope-placement-and-external-ids.md`](017-site-scope-placement-and-external-ids.md)
- [`018-audit-writer-and-database-enforcement.md`](018-audit-writer-and-database-enforcement.md)
- [`019-schema-foundation-before-production.md`](019-schema-foundation-before-production.md)
- [`020-legacy-identifiers-and-compact-file-locators.md`](020-legacy-identifiers-and-compact-file-locators.md)
- [`021-id-card-batch-and-distribution-lifecycle.md`](021-id-card-batch-and-distribution-lifecycle.md)
- [`022-attendance-intake-reconciliation-and-temporary-cards.md`](022-attendance-intake-reconciliation-and-temporary-cards.md)
- [`023-stable-dependency-baseline-and-upgrade-governance.md`](023-stable-dependency-baseline-and-upgrade-governance.md)
- [`024-tour-eoi-and-event-allocation.md`](024-tour-eoi-and-event-allocation.md)
- [`025-team-wise-seva-allocation.md`](025-team-wise-seva-allocation.md)
- [`026-recurring-contact-audience-exports.md`](026-recurring-contact-audience-exports.md)
- [`027-card-eligibility-and-paper-printing.md`](027-card-eligibility-and-paper-printing.md)
- [`028-retire-availability.md`](028-retire-availability.md)
- [`029-seva-demand-and-allocation-report.md`](029-seva-demand-and-allocation-report.md)
- [`030-default-assignable-seva-area-leaf.md`](030-default-assignable-seva-area-leaf.md)
- [`031-family-owned-household-address.md`](031-family-owned-household-address.md)
- [`032-retire-sevadar-skills.md`](032-retire-sevadar-skills.md)
- [`033-sevadar-attendance-corrections.md`](033-sevadar-attendance-corrections.md)
- [`034-develop-and-release-branch-model.md`](034-develop-and-release-branch-model.md)
- [`035-desktop-sqlite-journal-band.md`](035-desktop-sqlite-journal-band.md)
- [`036-editable-household-address.md`](036-editable-household-address.md)
- [`037-actions-artefact-retention.md`](037-actions-artefact-retention.md)
- [`038-tour-eoi-pull-sync.md`](038-tour-eoi-pull-sync.md)
- [`039-desktop-package-lan-server.md`](039-desktop-package-lan-server.md)
- [`040-canonical-card-id-and-card-lifecycle.md`](040-canonical-card-id-and-card-lifecycle.md)
- [`041-attendance-permissions-and-review-queue.md`](041-attendance-permissions-and-review-queue.md)
- [`042-todays-count-page.md`](042-todays-count-page.md)

## Decision States

`Draft -> Review -> Accepted | Rejected`; `Draft | Review | Accepted -> Superseded`

`Draft for review`, `Proposed direction`, `Ready for implementation` -> `Review`;
qualified `Draft - ...` -> `Draft`. None authorises implementation. Normalise before
acceptance. `Accepted` = decision approved, not implementation complete. Track
implementation separately. Accepted records predating gate need ratification evidence.

Material relationships use front-matter fields:

- `Amends:` changes part of accepted decision after this record accepted.
- `Amended by:` names accepted amendment on older record.
- `Supersedes:` replaces accepted decision after this record accepted.
- `Superseded by:` names replacement on older record.
- `Related:` links complementary records, authority unchanged.

Proposed amendments no effect until accepted. Affected specs stay blocked or use existing accepted decision unchanged.

## Topic Index

| Topic | Decisions |
|---|---|
| Identity, access and site scope | 001, 012, 014, 017, 018, 041, 042 |
| Database, time, schema and dependencies | 002, 007, 013, 019, 023 |
| Parity and product sequencing | 003, 031 |
| Fixtures, repositories, packaging and releases | 004, 008, 009, 034, 035, 037, 039 |
| Identifiers, QR and cards | 005, 006, 015, 017, 020, 021, 022, 040 |
| Media, files and PDF provenance | 010, 011, 013, 020, 021 |
| Attendance and temporary subjects | 012, 015, 016, 017, 022, 024, 033, 041, 042 |
| Tour EOI and allocation | 024, 038 |
| Ordinary seva staffing and allocation | 025, 029, 030 |
| Contact audience exports | 026 |
| Physical card eligibility and paper printing | 021, 027, 040 |
| Retired v2 scope | 028, 032 |
| Seva demand and allocation report | 029, 030 |
| Families and household address | 031 |

Before `Accepted`, record alternatives, consequences, migration impact, open risks,
owner/approvers and approval evidence. `Amends`/`Amended by` and `Supersedes`/
`Superseded by` must be reciprocal backlink pairs. Older accepted records missing
these fields require ratification.
