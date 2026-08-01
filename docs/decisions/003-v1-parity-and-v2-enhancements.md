# Decision 003: v1 Parity and v2 Enhancements

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product owner, Centre representatives, QA
Accepted: 2026-07-29 user approval with Spec 00 and Plans 16/17/18.
Clarified: 2026-08-01 Product owner confirmed v1 = old running Django SIMS and
v2 = current SIMS under development. Requirements-session instruction is approval
evidence for this terminology clarification; no disposition changed.

## Decision Requested

Define old Django v1 parity as retirement gate. Retain stronger current v2 waitlist
beyond limited v1 outcome, and retain current v2-only rotation as accepted enhancement
with its own contract/regression gate.

## Definitions and Evidence Baseline

- **SIMS v1** means old running Django application used before this rewrite, not an
  early v2 prototype, archived schema draft or generic "old behaviour". Canonical
  docs call it `old Django app`; machine-specific folder/repository names are evidence
  metadata only and must not become product terminology.
- **SIMS v2** means current application in this repository: FastAPI backend, React/
  Next.js frontend and associated migration/runtime contracts being developed now.
- Before any parity claim, approve one register-level v1 baseline manifest containing
  full source commit SHA where Git history exists, content digest for any source
  snapshot, deployed artefact/configuration digest, database schema/version and
  observed workflow evidence. Branch/release/folder names alone are mutable evidence.
- Where available source copies, packaged deployment and remembered production
  behaviour differ, do not average them. Product owner plus Centre representatives
  identify actual running v1 revision/outcome; QA verifies manifest/digests and each
  capability citation before parity acceptance.
- v1 parity preserves observable user/operational outcomes from frozen Django
  baseline. It does not require copying Django table names, admin layout, defects or
  unsafe implementation choices.
- v2 enhancement means stronger/new behaviour in current repository, explicitly
  dispositioned and tested without silently dropping required Django v1 outcome.

## Proposed Direction

- Every v1 feature receives `Keep`, `Enhance`, `Defer`, `Retire` or `Replace`
  disposition. `Enhance` means required v1 outcome stays while approved v2 behaviour
  adds to it.
- `Keep` requires observable parity acceptance tests, not matching table names.
- Every `Keep`/`Replace` claim cites frozen Django v1 source/behaviour evidence and
  current v2 implementation/test evidence. Folder presence alone is not proof.
- `Replace` requires v2 acceptance plus regression coverage for important v1
  outcomes.
- Waitlist retains contact-attempt history, caller assignment, planned leave,
  filters, pagination and remove/restore lifecycle. Old Django app had only limited
  waitlist behaviour; these stronger features are existing v2 enhancements developed
  in current app and must not be attributed to v1.
- Rotation retains cycle/proposal workflow, board/table views, lead feedback,
  waitlist intake and final roster exports, with stronger centre validation,
  history and audit. Rotation did not exist in old Django app; it is an existing v2
  enhancement, so acceptance proves current v2 contract/regression rather than v1
  parity.
- No feature is removed silently; `Retire` requires owner, reason, migration
  impact and user communication.
