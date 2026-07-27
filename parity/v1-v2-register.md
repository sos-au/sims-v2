# v1 to v2 Scope Register

Status: Draft for review
Date: 2026-07-26
Primary gate: legacy retirement and safe operating baseline

| ID | v1 capability | Current v2 evidence | Proposed disposition | Planned spec |
|---|---|---|---|---|
| PAR-001 | Sangat members and person records | Members CRUD exists | Enhance | `03-community-members-families.md` |
| PAR-002 | Families/households and phone-tree data | Families exist; phone-tree documents incomplete | Enhance | `03-community-members-families.md` |
| PAR-003 | Sevadar profiles and lifecycle | Register/edit/profile exists | Enhance | `04-sevadar-lifecycle.md` |
| PAR-004 | Skills | Backend catalogue exists; UI/query coverage incomplete | Enhance | `04-sevadar-lifecycle.md` |
| PAR-005 | Languages | Catalogue and many-to-many exists | Keep | `04-sevadar-lifecycle.md` |
| PAR-006 | Certificates/licences and scans | Metadata exists; secure document flow incomplete | Enhance | `05-documents-certificates-id-cards.md` |
| PAR-007 | Weekday availability | Implemented | Keep | `04-sevadar-lifecycle.md` |
| PAR-008 | Event/seva taxonomy | Hierarchical Seva Areas implemented | Enhance | `06-events-seva-taxonomy-assignments.md` |
| PAR-009 | Seva assignments | Implemented | Enhance | `06-events-seva-taxonomy-assignments.md` |
| PAR-010 | Events administration | Data exists; full CRUD/UI incomplete | Keep | `06-events-seva-taxonomy-assignments.md` |
| PAR-011 | Manual attendance | Implemented and redesigned; provenance, retrospective policy and audit controls incomplete | Enhance | `07-attendance-qr.md` |
| PAR-012 | QR check-in/out flow | Missing as operational flow | Keep | `07-attendance-qr.md` |
| PAR-013 | QR generation/reset | Generation/reset/revert exists; multi-level history and operational check-in incomplete | Enhance | `07-attendance-qr.md` |
| PAR-014 | ID-card register | Missing | Keep | `05-documents-certificates-id-cards.md` |
| PAR-015 | Card print extracts/templates | Missing | Keep | `05-documents-certificates-id-cards.md` |
| PAR-016 | Sangat attendance headcounts | Implemented fixed-zone version | Enhance | `07-attendance-qr.md` |
| PAR-017 | Photos/documents/media | File metadata, photo path and sevadar upload exist; protected access and full lifecycle incomplete | Enhance | `05-documents-certificates-id-cards.md` |
| PAR-018 | PDF profile summary | Client-side version exists; server provenance and immutable artefact absent | Enhance | `10-reports-exports.md` |
| PAR-019 | Operational reports | Limited exports; placeholder/static dashboard values remain | Keep | `10-reports-exports.md` |
| PAR-020 | Allocation/demand planning | Missing | Keep | `10-reports-exports.md` |
| PAR-021 | Bulk data import | v1 capability absent in v2; decision undocumented | Review | `11-data-import-migration.md` |
| PAR-022 | Users, roles and permissions | RBAC and centre scope implemented | Enhance | `01-identity-access.md` |
| PAR-023 | Change/audit history | Audit foundation partial; members, attendance, documents and read access incomplete | Keep | `12-audit-history.md` |
| PAR-024 | Waitlist | Enhanced contact/caller/planned-leave lifecycle implemented | Enhance and retain | `08-waitlist.md` |
| PAR-025 | Rotation/master-tour workflow | Enhanced cycle/roster workflow implemented | Enhance and retain | `09-rotation-roster.md` |
| PAR-026 | CSV/list exports | Partial feature exports only | Keep | `10-reports-exports.md` |
| PAR-027 | Data merge tooling | Migration scripts exist; reconciliation incomplete | Replace | `11-data-import-migration.md` |
| ENH-001 | Provider-neutral local authentication | First slice exists; not robust | Enhance | `01-identity-access.md` |
| ENH-002 | Duplicate detection and merge review | Not implemented | Enhance | `03-community-members-families.md` |
| ENH-003 | Field-level sensitive-data shaping | Not implemented | Enhance | `01-identity-access.md` |
| ENH-004 | Centre-scoped catalogues and cert gates | Partial | Enhance | `04-sevadar-lifecycle.md` |
| ENH-005 | Configurable document requirements | Not implemented | Enhance | `05-documents-certificates-id-cards.md` |
| ENH-006 | Local laptop profile | Partial SQLite support | Enhance | `13-local-deployment-offline.md` |
| ENH-007 | Notifications and criteria alerts | Not implemented | Defer after reports | `14-notifications-alerts.md` |
| ENH-008 | Digital forms | Not implemented | Defer | `14-notifications-alerts.md` |

## Approval Questions

- Is bulk import retained, replaced by a controlled migration tool, or retired?
- Are walk-in/contractor attendance records required before a person profile?
- Must existing printed QR cards continue working without reprint?
- Are all centres allowed to define local certificate/document requirements?
- Is local SQLite a supported operational profile or development convenience?
- Which reports and exports are required before legacy retirement?

## Acceptance Rule

No row becomes `Complete` from implementation presence alone. It needs linked
spec acceptance, migration evidence where relevant, backend tests, frontend
critical-flow evidence and independent QA.
