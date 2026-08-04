# Operational Parity: Documents, QR, Cards, Attendance and Reports

Status: Draft
Owner: Lead developer
Authority: `product-specs/05-documents-certificates-id-cards.md`,
`07-attendance-qr.md`, `10-reports-exports.md`, `12-audit-history.md`
Retirement gate: Plan 04 cannot remove availability report fields or selectors until
Decision 028 is Accepted and AV-04-04 is `RETIREMENT_ACTIVE`. As of 2026-08-05:
`AV-04-04` is `ACCEPTED`
(`evidence/retirement/plan-24-availability-handoff-acceptance.json`); removal
still waits on `RETIREMENT_ACTIVE`.

## Dependency Order

1. Audit/access policy and file storage contract.
2. Documents, certificates and ID-card metadata.
3. QR/token history and attendance resolver.
4. Sangat attendance zones and bulk roll-call.
5. Reports, exports and print artefacts.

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
