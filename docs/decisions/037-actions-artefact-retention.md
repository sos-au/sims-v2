# Decision 037: Actions artefact retention

Status: Accepted
Date: 2026-10-21
Owner: Lead developer
Approvers: Platform, QA, Security
Amends: [Decision 004](004-development-fixture-data.md) — the seven-day retention
and exact seven-day `created_at`/`expires_at` interval for `sims-qa-sqlite-<sha>`,
and its upload on every successful build;
[Decision 008](008-desktop-packaging-release-trains.md) — the per-merge seven-day
QA workflow artefact and the seven-day expiry of `UNSIGNED-TEST` development
packages.
Approval evidence: approved by the repository owner on 2026-10-21 after Actions
storage exhausted the monthly allowance and blocked every CI job. Sign-off from the
named approvers is not separately recorded and remains outstanding.

## Decision Requested

Actions artefact storage is billed in GB-hours against a monthly allowance. Seven
to ninety day retention on routine artefacts used the October allowance by
2026-10-15. Once it ran out, every job was refused before start, including jobs
that upload nothing. Cut stored bytes to what diagnosis and release actually need.

## Decision

- Every workflow artefact keeps `retention-days: 1`, except desktop RC artefacts.
- `sims-qa-sqlite-<sha>` uploads from Application CI only when the job fails. A
  passing commit's fixture is rebuilt locally from the same SHA.
- The QA fixture publication envelope records `expires_at` exactly one day after
  `created_at`; `verify_qa_fixture.py` rejects any other interval.
- `UNSIGNED-TEST` development packages expire one day after creation;
  `verify_release_manifest.py` rejects any other interval.
- Desktop RC artefacts (`sims-desktop-<target>-rc`, `sims-desktop-qa-<tag>-rc`)
  keep only the latest RC. Once every artefact of a new RC run has uploaded, that
  run deletes RC artefacts from earlier runs. Ninety-day retention stays as the
  backstop when no newer RC follows.

## Consequences

- QA testers download a CI fixture only from a failed run, within one day. A
  passing build's fixture comes from a local build at the tested SHA.
- A development package must be downloaded within one day of its run.
- Stable promotion accepts only the latest RC run ID. Promoting an older RC needs
  a new RC tag.
- The RC QA envelope still records a one-day expiry while the artefact is held
  for up to ninety days. The envelope expiry describes the publication contract,
  not the RC backstop.

## Alternatives Considered

- Keep seven days and buy storage: rejected; the bytes held were not used.
- Disable artefact uploads entirely: rejected; failed-run evidence and RC
  promotion both depend on them.
