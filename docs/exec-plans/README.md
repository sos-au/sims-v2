# Execution Plans

Use active ExecPlan for high-risk, multi-file, migration, security, cross-centre, deployment or multi-session work.

- Active plans live in [`active/`](active/).
- Accepted plans move to [`completed/`](completed/) only after evidence and QA.
- One plan owns one outcome.
- Plan records red evidence, exact files, commands, recovery, handoff.
- No implementation starts from unapproved plan.

## Plan States and Conformance

`Draft -> Review -> Approved -> Active -> Completed | Abandoned | Superseded`

- `Approved`: authority decisions accepted, owning specs approved, required headings present, approvers named, recovery/validation reviewable.
- `Active`: approved plan has short-lived feature branch and red baseline.
- `Completed`: implementation, independent QA, rerun, final evidence accepted.

`active/` = directory for living plans, not proof of `Active` status. Every checkpoint updates `Progress`; only scope/risk-changing facts enter `Discoveries`; material choices enter `Decision Log`. Empty evidence stays unchecked. CI must eventually validate metadata, headings, links, coverage map before approval.

## Planned Sequence

Filename prefixes = stable plan IDs, not order.

| Order | Gate/outcome | Active plan |
|---|---|---|
| 0 | Current baselines and red validators | [00 Package 1](completed/00-foundation-and-quality.md#package-1-current-baseline) |
| 1 | Repository consolidation preflight | [06](completed/06-monorepo-migration-preflight.md) |
| 1a | Repository cutover | [11](completed/11-monorepo-cutover.md) |
| 1b | Toolchain, dependencies and quality gates | [00](completed/00-foundation-and-quality.md) |
| 2 | Principal/account/session schema | [01 Package 1](completed/01-identity-local-auth.md#package-1-schema) |
| 2a | Site-placement schema foundation | [12 Package 1](active/12-schema-foundation-and-reconciliation.md#package-1-site-scope-foundation) |
| 2b | Audit writer foundation | [10](active/10-audit-evidence-foundation.md) |
| 2c | Provider-neutral local auth runtime | [01 Packages 2-3](completed/01-identity-local-auth.md#package-2-local-auth) |
| 2d | Identity MFA, durable throttling, username policy, recovery and auth browser QA | [16](active/16-identity-security-hardening.md) |
| 2e | Application observability and logging | [20](active/20-observability-and-logging.md) |
| 2f | Retire unintended sevadar availability before schema freeze | [24](active/24-retire-availability.md) |
| 4 | Core migration/reconciliation | [02](active/02-parity-core-and-migration.md) |
| 5 | Development fixtures | [05](completed/05-development-fixtures.md) |
| 5a | User identifiers and QR credentials | [15](active/15-identifiers-and-qr.md) |
| 5b | Operational demo fixture release gate | [17](active/17-operational-demo-fixtures.md) |
| 6 | Operational parity | [04](active/04-operational-parity.md) |
| 7 | Waitlist/rotation hardening | [03](active/03-waitlist-rotation-hardening.md) |
| 8 | Profile/centre/check-in quality | [07](active/07-profile-quality-centre-operations.md) |
| 8a | Remove event dependency from Sangat attendance | [07a](active/07a-drop-event-from-sangat-attendance.md) (Review) |
| 9 | Media/documents/reports | [08](active/08-media-documents-reporting-runtime.md) |
| 9a | Seva demand and allocation report (PAR-020) | [25](active/25-seva-demand-and-allocation-report.md) |
| 9b | Named documents and certificate evidence (PAR-006 / PAR-017 / ENH-005) | [09b](active/09b-named-documents-and-certificate-evidence.md) (Review) |
| 9c | Retire skills, enforce Sevadar photo ownership and add family phone-tree files | [29](completed/29-retire-skills-and-sangat-photo-upload.md) (Completed) |
| 10 | Attendance provenance/LAN HTTPS/local recovery | [09](active/09-attendance-provenance-and-lan-https.md) |
| 11 | Final cross-cutting integrity/freeze | [12 Packages 2-4](active/12-schema-foundation-and-reconciliation.md#package-2-time-and-integrity) |
| 12 | Packaging/release foundation | [14](active/14-desktop-packaging-release.md) |
| 13 | Tour EOI/allocation | [13](active/13-tour-eoi-and-event-allocation.md) |

## Future Enhancements

These plans are non-blocking for v1 parity/release unless Product later promotes
them into the required sequence.

| Outcome | Plan |
|---|---|
| Optional mobile wallet ID-card channel | [19](active/19-mobile-wallet-id-cards.md) |
| Monthly contact-audience snapshots/deltas and Google Contacts export | [21](active/21-recurring-contact-audience-exports.md) |
| PVC request eligibility and calibrated paper printing | [22](active/22-card-eligibility-and-paper-printing.md) |
| Offline in-app notification task inbox | [23](active/23-notification-task-inbox.md) |
| Bounded bulk selection and profile/card operations | [30](completed/30-bulk-selection-and-profile-operations.md) (Completed) |
| Manual attendance review queue and role permissions | [31](active/31-backdated-attendance-review.md) (Active) |
| Canonical card ID and card lifecycle | [32](active/32-canonical-card-id.md) (Approved) |
Plans 21-23 remain Draft and non-blocking for v1 parity. ACS/SES delivery and digital
forms are outside Plan 23; Product may promote approved in-app task work separately.

Spec-to-plan coverage and decision authority live in [`product-specs/README.md`](../product-specs/README.md). `None` = deliberately deferred; every non-deferred spec needs at least one owning plan before approval.
