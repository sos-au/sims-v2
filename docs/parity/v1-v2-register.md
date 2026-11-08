# v1 to v2 Scope Register

Status: Draft for review
Date: 2026-07-26
Primary gate: legacy retirement and safe operating baseline
Version baseline: Decision 003 defines v1 as previous running Django SIMS and v2 as
current FastAPI/React repository. Exact Django revision/deployed variant remains
required evidence before parity completion.
Register v1 baseline ID: `PENDING-FROZEN-DJANGO-BASELINE`. One approved manifest must
replace this value before any row completes; all parity rows inherit that baseline and
cite capability-specific code/workflow evidence within it.

| ID | Capability / scope item | Current v2 evidence | Proposed disposition | Planned spec |
|---|---|---|---|---|
| PAR-001 | Sangat members and person records | Members CRUD exists | Enhance | `03-community-members-families.md` |
| PAR-002 | Families/households and phone-tree data | Families and protected phone-tree upload/replace/delete exist | Keep; extend historical membership later | `03-community-members-families.md` |
| PAR-003 | Sevadar profiles and lifecycle | Register/edit/profile exists | Enhance | `04-sevadar-lifecycle.md` |
| PAR-004 | Skills | Retired from v2 by Decision 032; historical migration evidence remains archived | Retire from v2; do not migrate | `04-sevadar-lifecycle.md`, `../decisions/032-retire-sevadar-skills.md` |
| PAR-005 | Languages | Catalogue and many-to-many exists | Keep | `04-sevadar-lifecycle.md` |
| PAR-006 | Certificates/licences and scans | Metadata exists; secure document flow incomplete | Enhance; owned by Plan 09b (Review). Evidence: File-first `file_id` only (PR #113); presentation download names `SVD-{number}-{typecode}-v{NN}.{ext}` (Plan 09b Package 3) | `05-documents-certificates-id-cards.md` |
| PAR-007 | Weekday availability | Genuine v1 capability confirmed in Decision 028; [`database-schema-draft-202606.md`](../archive/database-schema-draft-202606.md#sevadar_availability) records historical table shape; v2 runtime drop is merged, while frozen Django revision/workflow, row/hash verification and communication remain pending | Retire from v2; no Django-to-v2 migration or new v2 development. Final status waits for current-main QA and disposal evidence | `04-sevadar-lifecycle.md`, `../decisions/028-retire-availability.md` |
| PAR-008 | Event/seva taxonomy | Hierarchical Seva Areas implemented | Enhance | `06-events-seva-taxonomy-assignments.md` |
| PAR-009 | Seva assignments | Person-first create/edit/finish exists; atomic move/replace, date/status enforcement and vacancy impact are missing | Enhance with team-wise transition | `06-events-seva-taxonomy-assignments.md` |
| PAR-010 | Events administration | Centre-scoped event CRUD, date validation, audit evidence and `/settings/events` administration UI implemented; active event consumers retain bounded selectors | Keep | `06-events-seva-taxonomy-assignments.md` |
| PAR-011 | Manual attendance | Implemented and redesigned; provenance, retrospective policy and audit controls incomplete | Enhance | `07-attendance-qr.md` |
| PAR-012 | QR check-in/out flow | Missing as operational flow | Keep | `07-attendance-qr.md` |
| PAR-013 | QR generation/reset | Generation/reset/revert exists; multi-level history and operational check-in incomplete | Enhance | `07-attendance-qr.md` |
| PAR-014 | ID-card register | Physical register shipped; Paper Print PDF shipped (PAR-015 partial); Badgy still open. Decision 040 implemented (Plan 32, 2026-11-09): card ID made with the profile; print, mark printed, handover, QR reset and undo, revoke, reinstate and new card from the ID Cards screen, the register entry and the profile, with a plain card history | Keep | `05-documents-certificates-id-cards.md` |
| PAR-015 | Card print extracts/templates | Partial — **Paper Print (PDF)** shipped (Plan 08 2b-paper); **Badgy Print (XLSX)** open | Keep | `05-documents-certificates-id-cards.md` |
| PAR-016 | Sangat attendance headcounts | Implemented fixed-zone version | Enhance | `07-attendance-qr.md` |
| PAR-017 | Photos/documents/media | Sevadar photo path and family phone-tree files use protected File storage; broader document lifecycle remains | Enhance; document slots/ingest (PR #112) + presentation download names (Plan 09b Package 3); headshots/cards remain Plan 08; doc/cert bulk zip deferred | `05-documents-certificates-id-cards.md` |
| PAR-018 | PDF profile summary | Server profile PDF with provenance headers shipped (RPT-07); Decision 013 RECORD immutable artefact still open | Partial | `10-reports-exports.md` |
| PAR-019 | Operational reports | Spec 10: RPT-01 + RPT-04 + RPT-07 + **RPT-08** shipped 2026-08-06. Hub also has allocation + compliance. **Gaps** date-range ranking UI (RPT-02), dedicated today’s count (RPT-03). Live-event/allocation dashboard cards still static | Keep all v1 `master` outputs before retirement; enhance later | `10-reports-exports.md` |
| PAR-020 | Allocation/demand planning | Missing: no effective-dated staffing requirements, derived vacancies, team allocation board or owned vacancy follow-up | Keep; bounded Plan 25 adapter/report slice is accepted under Decision 029, while canonical staffing writes remain gated on Decision 025; team-board gaps remain open | `06-events-seva-taxonomy-assignments.md`, `10-reports-exports.md` |
| PAR-021 | Bulk data import | v1 capability absent in v2; attendance and likely EOI still need controlled import paths | Keep via reviewed staging and reconciliation | `11-data-import-migration.md` |
| PAR-022 | Users, roles and permissions | RBAC and centre scope implemented | Enhance | `01-identity-access.md` |
| PAR-023 | Change/audit history | Core audit foundation, member/attendance/document writes, protected file reads and scoped explorer/export shipped; card lifecycle, generated-output evidence, retention and external journal remain open | Enhance | `12-audit-history.md` |
| PAR-024 | Waitlist | Old Django app had limited waitlist; current v2 has enhanced contact/caller/planned-leave lifecycle | Enhance | `08-waitlist.md` |
| PAR-026 | CSV/list exports | Spec 10: shipped RPT-01 + RPT-04 + **RPT-08** register CSVs, **EXP-01–06** list CSVs (2026-08-06), attendance dashboard, sangat-attendance, allocation, compliance CSVs (+ rotation/audit non-parity). **Gaps** EXP-08 deferred (Product-named cert/doc lists). Availability list CSV Retired (Decision 028) | Keep all non-retired v1 `master` exports before retirement; enhance later | `10-reports-exports.md` |
| PAR-027 | Data merge tooling | Migration scripts exist; reconciliation incomplete | Required controlled v1-to-v2 migration tool before release | `11-data-import-migration.md` |
| ENH-001 | Provider-neutral local authentication | First slice exists; not robust | Enhance | `01-identity-access.md` |
| ENH-002 | Duplicate detection, temporary attendance subjects and merge review | Not implemented; Melbourne v1 pilot reportedly uses dummy permanent-looking profiles/cards as workaround | Required first-class provisional issue/link/promote/merge journey; dummy identity/media values prohibited in permanent and temporary records | `03-community-members-families.md`, `07-attendance-qr.md` |
| ENH-003 | Field-level sensitive-data shaping | Not implemented | Enhance | `01-identity-access.md` |
| ENH-004 | Centre-scoped catalogues and cert gates | Partial | Enhance | `04-sevadar-lifecycle.md` |
| ENH-005 | Centre-configurable document requirements | Partial (`is_required` only); full expiry/review/waiver/check-in rules open | Required parameterised centre config; owned by Plan 09b (Review). Catalogue codes + checklist/waiver (PR #112); presentation names Package 3. Residual: check-in applicability if Product expands | `05-documents-certificates-id-cards.md` |
| ENH-006 | Local SQLite laptop profile | Partial SQLite support | Default release profile with runtime/migration evidence | `13-local-deployment-offline.md` |
| ENH-007 | In-app notification task inbox and criteria alerts | Not implemented; dashboard attention values are static | Add centre-configurable offline task inbox after source metadata/selectors; ACS/SES delivery deferred | `14-notifications-alerts.md` |
| ENH-008 | Digital forms | Not implemented | Defer | `14-notifications-alerts.md` |
| ENH-009 | Monthly contact audience/WhatsApp preparation | Manual SIMS v1 export, spreadsheet attendance filtering, shared-number deduplication and Google Contacts import | Add first-class policy/snapshot/delta/export workflow; direct WhatsApp integration deferred | `22-recurring-contact-audience-exports.md` |
| ENH-010 | PVC eligibility and paper card printing profiles | Existing A4 PDF places front/back faces next to each other; operator folds at centre seam and sleeves card. Attendance checked per request. | Retain fold-and-sleeve output unchanged; add optional calibrated A4/A3 duplex profile with front/back aligned on opposite sheet sides, plus centre-configurable PVC gate and paper/temporary alternatives | `23-card-eligibility-and-paper-printing.md` |
| ENH-011 | Rotation/master-tour workflow | Absent from old Django app; enhanced cycle/roster workflow exists in current v2 | Retain as v2-only enhancement with contract/regression evidence; exclude from v1 parity count | `09-rotation-roster.md` |

## Resolved Release Requirements

- Bulk import remains for attendance and likely Tour EOI through controlled staging,
  reconciliation and audit. A reviewed v1-to-v2 migration tool is required before
  release; existing scripts may be reused only after inventory, idempotency and
  reconciliation checks.
- New sevadars may arrive before an onboarding form, permanent profile or issued ID
  card exists. Attendance must support provisional attendance subjects and temporary
  card assignment, then later link or promote to the permanent profile without
  losing attendance, card, document, source-row or audit history.
- Duplicate profile merge is required for both migration ambiguity and operator data
  entry mistakes. Merge must preserve scattered attendance and related records, or
  quarantine conflicts for review.
- Existing printed QR cards must continue resolving without reprint unless a specific
  card/token is explicitly retired with migration evidence and operator sign-off.
- Centres can define local certificate and document requirements through
  parameterised centre-level configuration. Release cannot hard-code one centre's
  checklist as global behaviour.
- Local SQLite is the default initial release profile, not a development convenience.
  It still needs migration, backup, restore, single-writer and recovery evidence
  before support is claimed.
- Every report and export that exists in v1 is required before legacy retirement.
  Reporting enhancements continue after parity.

## Open Design Follow-ups

- Temporary-subject/new-sevadar user journey: gate intake, later onboarding, promotion to a
  permanent profile and duplicate-merge review UX.
- Exact per-centre certificate/document configuration UI, permission model and
  effective-date/versioning rules.
- Spec 10 Plan step 1 catalogue inventory done (Django `origin/master` ↔ v2
  `origin/main`); remaining work is implement open RPT-/EXP- gaps and attach
  golden fixtures before PAR-019 / PAR-026 close.
- Pending Decision 025 acceptance: ordinary seva allocation becomes team-first;
  requirements define expected posts, dated assignments define occupancy, vacancies
  remain visible, and move/replace atomically closes conflicting old records.
- Team-to-taxonomy mappings, required role/count templates, concurrent-seva conflict
  rules, allowed vacancy reasons/review cadence and requirement-maintenance ownership.

## Acceptance Rule

No row becomes `Complete` from implementation presence alone. It needs linked
spec acceptance, migration evidence where relevant, backend tests, frontend
critical-flow evidence and independent QA.
