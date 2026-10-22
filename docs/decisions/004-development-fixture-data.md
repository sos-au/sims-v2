# Decision 004: Development Fixture Data

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Security, QA, Product
Amended by: [Decision 037](037-actions-artefact-retention.md) — one-day retention,
failure-only Application CI upload and one-day envelope expiry.
Approval evidence: User approved Decision 004 for completion on 2026-07-28.

## Decision Requested

Devs need repeatable SQLite env, useful static data. No mutable DB or prod snapshot in Git.

## Decision

- Commit deterministic seed definitions + fixture files. Not working SQLite file.
- Run migrations, then `seed_reference_data` and `seed_demo_data` via one command.
- Build every generated DB from empty file with `alembic upgrade head` before seeding. Checked-in SQLite snapshot never schema authority.
- Approved read-only source DB only for extracting explicit allowlist of non-sensitive reference/catalogue values.
- Keep extracted output as reviewed JSON/CSV or seed definitions. Never copy source DB, never connect app to it.
- Synthetic demo people + credentials stay separate from imported reference values.
- Store all dev accounts with obvious non-production credentials. Startup guard blocks them in prod.
- Ignore generated `.local/*.db`, `db.sqlite3`, `*.db-wal`, `*.db-shm`, uploaded files.
- Every PR builds/validates seeded DB in unprivileged read-only job. QA-labelled/
  manual publication runs only from reviewed base-branch workflow, gets no PR code
  secrets/write token, aborts if head/base/tested-merge SHA changed. Every
  successful `main` merge publishes tested SHA. Only named QA/maintainer with write
  permission may approve publication environment. PR artefact visibly
  `UNTRUSTED-UNMERGED`, never used for release.
- Privileged publisher uses fresh isolated runner at reviewed base workflow SHA.
  Never checks out/executes PR code, invokes package hooks, restores PR caches or
  shares writable cache/workspace with untrusted job. Downloads exact run ID,
  artifact ID/name/digest as inert data, verifies with base-controlled allowlisted
  tooling, rechecks approvals/SHA through provider API, then uploads. Untrusted
  archive cannot choose paths, commands, environment, destination or metadata.
- Upload `sims-qa-sqlite-<tested-sha>` to GitHub Actions with `retention-days: 7`;
  undefined default is 90 days. Repository/organisation maximum must allow >=7
  days; publication records API `created_at`/`expires_at`, requires difference
  exactly seven days within platform timestamp precision. Shorter or longer fails,
  artefact removed. External actions/reusable workflows use reviewed full
  commit SHAs.
- Inner build manifest, inside archive, records PR head/base/tested-merge SHA,
  unprivileged build run ID/attempt, migration head, seed/generator versions, row
  counts, per-file SHA-256 and action SHAs. Cannot record its containing archive
  digest or post-upload API values.
- Separately signed publication envelope records inner-manifest digest, source and
  publisher run IDs/attempts, trust class/event/ref, repository, reviewed workflow
  path + commit SHA, tested source SHA, artifact ID/name/archive digest, attestation
  subject/producer and API `created_at`/`expires_at`. Verifier allowlists producer,
  workflow, event/ref and trust class, then verifies envelope -> archive -> inner
  manifest -> files.
  Repo read access required. Download via run summary or
  `gh run download RUN_ID -n sims-qa-sqlite-<tested-sha>`.
- Development fixture compressed cap 20 MiB; expanded cap 50 MiB. Platform owner reviews Actions
  storage/GB-hour monthly; 80% quota alert blocks optional upload, not test result,
  and run summary names owner/recovery. Missing required `main` artefact fails loud.
- Formal RC QA uses unique immutable tag/release and matching fixture asset. Enable
  immutable releases (or equivalent no-overwrite control), protected tag ruleset,
  environment approval, least-privilege release token, isolated signing key.
  Publish draft once complete; verify tag SHA, release attestation, asset digest.
  Never move/reuse tag, replace asset or use mutable `fixtures-latest` alias.
- Artefact holds synthetic/reference data only, known non-production credentials,
  DB and inner build manifest. Durable demo marker blocks production seed/startup. Synthetic
  contacts use reserved/test sinks, outbound integrations stay disabled.
  Excludes source data, secrets, uploads, WAL/SHM, dev residue. Never Git.
- Source access alone does not authorise extraction. Confirm DB path, tables, columns, row filters, sanitisation, review owner before running it.
- Synthetic-contact collision check runs inside approved source boundary. Authorised,
  audited checker accepts only candidates satisfying reserved-value policy. Signs
  policy version + candidate-set digest + result. Export pass token only; keep
  failures/count inside source boundary. Never export real contact values, hashes or
  row identifiers. Reject arbitrary probing sets and rate-limit requests.
- Keep audited fixture manifest with seed version, source/provenance digest, generator version, expected row counts.

## Alternatives

| Alternative | Decision |
|---|---|
| Commit SQLite database | Reject: binary drift, hidden data, merge conflicts, secret/PII risk. |
| Commit SQL dump | Reject as primary: less deterministic across dialect/schema versions. |
| Commit deterministic fixtures and seed script | Accept: reviewable, repeatable, migration-aware. |
| Allowlisted non-sensitive source extraction plus synthetic demo seed | Accept: reference parity, no people or prod state imported. |
| Download a shared dev DB | Reject: hidden dependency, uncontrolled sensitive data. |

## Acceptance

- Fresh checkout creates identical reference/demo state from empty DB.
- Seed idempotent, versioned.
- Tests use separate disposable DB.
- Prod rejects demo seed and known dev credentials.
- Extracted fixtures hold only approved non-sensitive reference values.
- Synthetic fixtures hold no personal/sensitive data.
- CI proves empty DB migrates and seeds on every PR.
- Authorised QA PR and `main` artefacts expire after seven days. Tagged RC/release
  assets match tagged build, stay under release retention.
- Tester run-summary/CLI download, checksum, expiry, denied-access paths documented and tested.
- Stale PR, short retention, oversized artefact, quota warning, action-tag drift,
  long retention, untrusted cache/workspace, wrong producer, moved tag and release-
  asset overwrite tests fail closed.

## Operational References

- [GitHub workflow artifact download](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-workflow-runs/downloading-workflow-artifacts)
- [GitHub organisation artifact retention](https://docs.github.com/en/organizations/managing-organization-settings/configuring-the-retention-period-for-github-actions-artifacts-and-logs-in-your-organization)
