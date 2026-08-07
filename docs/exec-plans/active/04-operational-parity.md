# Operational Parity: Documents, QR, Cards, Attendance and Reports

Status: Active
Owner: Lead developer
Authority: `product-specs/05-documents-certificates-id-cards.md`,
`07-attendance-qr.md`, `10-reports-exports.md`, `12-audit-history.md`
Approval evidence: User approved Plan 04 to proceed to development on 2026-08-06.
Feature branch: `feat/plan15-qr-checkin`
Retirement gate: Plan 04 cannot remove availability report fields or selectors until
Decision 028 is Accepted and AV-04-04 is `RETIREMENT_ACTIVE`
(`evidence/retirement/plan-24-availability-retirement-active.json`).

## Dependency Order

1. Audit/access policy and file storage contract.
2. Documents, certificates and ID-card metadata — ID cards / print remain
   Plan 08; named documents + certificate evidence owned by
   [Plan 200](200-named-documents-and-certificate-evidence.md) (Active).
3. QR/token history and attendance resolver.
4. Sangat attendance zones and bulk roll-call.
5. Reports, exports and print artefacts — Spec 10 Plan step 1 catalogue
   inventory (2026-08-06) lists open PAR-019 / PAR-026 gaps against Django
   `origin/master` and v2 `origin/main`; implement remaining RPT-/EXP- IDs and
   golden fixtures before claiming operational report parity.

## Package Gates

Each package must prove:

- centre and field-level access;
- bounds and timeout;
- migration/reconciliation impact;
- artefact storage and cleanup;
- audit/access evidence;
- browser/runtime result;
- independent QA.

## Exit Criteria

All required v1 operational workflows are either implemented and accepted or
explicitly deferred/retired in the parity register with owner, reason and user
communication plan.

## Current Development Package

Package 3, QR/token history and attendance resolver, is the current development
slice. Plan 15 owns credential history and resolution; Plan 04 owns the operator
scan, confirmation and attendance result path. This does not claim full Plan 04
parity completion.

- [x] QR resolver and credential lifecycle baseline exists.
- [x] Red backend QR, provenance and authorisation baseline captured.
- [x] Server-owned QR attendance capture records `QR` and `CARD_SCAN`.
- [x] Browser scan, manual token fallback and confirmation flow implemented.
- [ ] Existing-card browser evidence, LAN HTTPS evidence and independent QA remain.
