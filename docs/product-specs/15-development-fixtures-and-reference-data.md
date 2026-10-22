# Development Fixture and Reference Data

Status: Approved
Owner: Lead developer
Approvers: Platform, Security, QA, Product
Last reviewed: 2026-07-28
Approval evidence: User approved Decision 004/spec completion on 2026-07-28.
Primary scope label: reliability
Secondary scope labels: security
Domain labels: fixtures, SQLite, CI artefacts, QA
Target phase: Platform foundation
Authority: `decisions/002-database-and-local-deployment.md`,
`decisions/004-development-fixture-data.md`

## Outcome

Devs make deterministic SQLite DB. No personal/operational production data received or committed. Approved non-sensitive reference values may use reviewed allowlisted extraction.

## Authority

- Decision 002: disposable SQLite test/local profile evidence.
- Decision 004: deterministic fixtures + QA artefact policy. Accepted.
- Plan 05 Package 1 implemented deterministic authored fixtures and CI artefact checks.

## Implementation Status

- Current: deterministic reference/demo fixture files, reset/seed CLI, durable demo
  marker, production guard, CI archive verification and one-day untrusted Actions
  artefact upload on failed runs are implemented.
- Required before release: Plan 17 adds operational synthetic members, families,
  sevadars, assignments, waitlist and rotation rows to the reviewed demo seed.
- Deferred: optional source extraction was not run; authored reference fixtures are
  used.
- Handoff: trusted main/RC/release fixture publication remains Plan 14 scope after
  Plan 17 operational fixture acceptance.

## Scope

- In: reference/synthetic fixtures, reset/seed, manifest, CI validation/download.
- Out: production people/credentials/attendance/uploads, shared mutable databases.

## Contracts

- Build from empty migrated DB. Fixture inputs stay reviewable text.
- Local/test/QA DBs separate + disposable.
- Manifest/checksum names exact code, migration, seed inputs.
- Demo credentials fail production startup.
- Fixture records carry durable demo-dataset marker. Production rejects demo seed command and startup against any demo-marked dataset, independent of credentials.
- Release candidate fixture must include the Plan 17 operational demo dataset;
  centre/user-only fixtures are not sufficient for production-release QA.
- Synthetic emails use `.invalid`. Phones use reserved/test sinks. Outbound email,
  SMS, webhooks stay disabled. Authorised/rate-limited source-boundary checker accepts
  reserved candidates only. Exports signed pass token binding policy + candidate-set
  digest. Failures/count and all real values/hashes/row IDs stay inside source.
- Upload/download never exposes source data, secrets, WAL/SHM, uploads.

## Data Classes

| Class | Source | Git policy |
|---|---|---|
| Schema | Alembic migrations | Commit migrations. |
| Roles/permissions | Versioned seed migration | Commit seed definition. |
| Centres/catalogues | Approved allowlisted extraction or authored synthetic fixture | Commit only reviewed sanitised JSON/CSV or seed definitions. |
| Demo users/people | Deterministic synthetic fixture | Commit only synthetic values. |
| Generated SQLite DB | Local bootstrap | Gitignored, including `db.sqlite3`, WAL/SHM files. Recreate on demand. |

## Commands

Implemented local/QA flow:

```text
DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked python -m app.cli db reset --profile qa
DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked alembic upgrade head
DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked python -m app.cli seed reference
DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked python -m app.cli seed demo
```

## Reference Fixture Format

- JSON preferred for hierarchical/nested values: centre, category, area, sub-area definitions.
- CSV suits flat catalogues + reviewed tabular imports.
- Plain TXT not fixture contract — lacks types, stable keys, schema validation.
- Every fixture set has manifest: schema version, seed version, generator version, source/provenance digest, expected row counts.
- Fixture records use stable seed keys/codes for idempotent upsert. Generated SQLite IDs not copied from production.

## Generated Database Policy

Repo holds migrations + fixture inputs, not mutable SQLite DB. CI starts from empty file, runs `alembic upgrade head`, runs reference + synthetic seeders, validates counts/constraints, attaches result as commit-specific QA artefact. Devs may generate same file locally. Stays ignored + disposable.

Workflow artefact policy:

- PR CI always builds/validates in unprivileged read-only context. Base-controlled authorised workflow uploads only after QA label/manual approval and rechecks tested head/base/merge SHA, run ID/attempt and stale-head state. PR code receives no publication/signing secrets or write token. Named QA/maintainer approves. Artifact marked `UNTRUSTED-UNMERGED` and cannot become release input.
- Publisher uses fresh isolated runner and reviewed base workflow SHA. Treats PR output as inert data by exact run/artifact ID/name/digest. Never executes PR code/hooks, restores PR caches or shares writable cache/workspace. Trusted verifier controls paths, commands, metadata and destination.
- Failed Application CI runs upload `sims-qa-sqlite-<tested-sha>` to GitHub Actions for one day ([Decision 037](../decisions/037-actions-artefact-retention.md)). Passing runs upload nothing; build the fixture locally at the tested SHA. Artifact URL/digest in run summary.
- Testers need repo read access, use run summary or
  `gh run download RUN_ID -n sims-qa-sqlite-<tested-sha>`.
- Formal RC QA downloads immutable matching fixture from tagged prerelease/release.
- Artifact filename contains full tested SHA only. Inner build manifest names PR
  head/base/tested-merge SHA, build run ID/attempt, migration head, seed/generator
  versions, counts, per-file SHA-256 and action SHAs. Separate signed publication
  envelope binds inner-manifest digest, build/publisher runs, trust class/event/ref,
  repository/workflow path + commit SHA, tested SHA, artifact ID/name/archive digest,
  attestation subject/producer and API `created_at`/`expires_at`. Expiry minus creation
  = one day within platform precision. Verify allowlisted envelope producer/event/
  ref/trust class, then archive, inner manifest, files. No rolling alias.

## Acceptance

- [x] Empty SQLite DB becomes usable in one documented sequence.
- [x] Repeated seed gives stable IDs/values through idempotent upserts.
- [x] Production seed/startup rejects durable demo marker and known credentials.
- [x] Raw source DB, people, credentials, attendance and operational records never enter fixture.
- [x] Source extraction skipped; authored reference/demo fixtures are tracked by committed file digests.
- [x] CI builds/validates from empty state and uploads one-day untrusted commit-specific workflow artefact on failure.
- [x] Test DB stays separate from developer fixture DB.
- [x] Manifest, not filename, records migration and fixture versions.
- [ ] Plan 17 operational demo fixture covers members, families, sevadars,
  assignments, waitlist and rotation from reviewed synthetic inputs before release.
- [ ] Tester download/access/expiry/checksum instructions + tagged RC fixture path verified by Plan 14.
- [x] Development artefact <= 20 MiB compressed and 50 MiB expanded. Release/RC
  artefact limits remain governed by their owning release plan.
- [ ] Trusted main/RC publisher rejection tests remain Plan 14 scope.

## Test First

- Fail seed from non-empty/unmigrated DB, non-idempotent rerun, wrong counts, source PII, production demo credentials, test/dev DB reuse.
- Fail missing manifest/checksum, default 90-day retention, stale commit fixture, denied tester access, wrong attestation producer, untrusted cache/workspace, source-contact export or tagged fixture/build mismatch.

## Implementation Plan

1. Approve fixture classes, source allowlist, Decision 004.
2. `apps/backend/app/cli`, `fixtures`, `app/tests`: deterministic seed/manifests, durable demo marker and reset command with red tests.
3. `.github/workflows`, `scripts/verify_qa_fixture.py`: unprivileged PR build, base-controlled publication, one-day retention, stale-SHA/digest checks.
4. Release workflow/runbook: immutable unique RC fixture publication and tester download/verification.

## Verification

- `apps/backend`: commands under `## Commands`, then
  `uv run --locked pytest app/tests -q`. Expected manifest counts/hash repeat and zero production-contact collisions.
- Monorepo root: `uv run python scripts/verify_qa_fixture.py <archive> <manifest>
  <publication-envelope>`. Expected tested SHA, migration, inner/archive digests,
  allowed trust class/producer and exact one-day creation/expiry interval pass.
- GitHub: `gh run download RUN_ID -n sims-qa-sqlite-<tested-sha>`. Read-authorised tester succeeds, unauthorised user denied, expired artefact unavailable.
- Broader: migrations, local bootstrap, full-SHA action pins, size/quota alerts, immutable tagged RC release.
- Independent QA: tester downloads correct fixture, rejects stale/wrong build.

## Recovery

Delete/rebuild local/workflow fixture from migrations + seed inputs. Source data/secret leak: stop publication, preserve evidence/access logs, remove available artefact, rotate credentials, notify Security/Privacy and affected owners, then issue incident report. Downloaded copies not revocable. Never replace immutable RC asset: withdraw compromised release, publish new unique RC tag/asset linked to incident. Never patch SQLite or reuse tag.

## Final Evidence

Seed/manifest versions, exact commands/results, artefact URLs, digests/expiry, QA disposition and residual risks. Optional source allowlist/pass token and tagged RC match are recorded only if those scopes run.
