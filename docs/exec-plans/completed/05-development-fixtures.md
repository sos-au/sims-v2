# Development Fixtures

Status: Completed
Owner: Lead developer
Approvers: Platform, Product, Security, QA
Date: 2026-07-27
Authority/spec: [Spec 15](../../product-specs/15-development-fixtures-and-reference-data.md),
[Decision 002](../../decisions/002-database-and-local-deployment.md),
[Decision 004](../../decisions/004-development-fixture-data.md)
Scope label: reliability/security
Approval evidence: Decision 004/spec completion approved on 2026-07-28; Plan 05 Package 1 gates rerun on 2026-07-28.
Feature branch: `chore/complete-foundation-fixtures`

## Purpose

Build deterministic synthetic/reference dev data + short-lived QA SQLite artefacts. No prod data, no mutable shared DBs, no release publication.

## Progress

- [x] Decision 004 accepted; spec 15 approved; Plans 00/11 handoffs accepted.
- [x] Fixture/publisher/extraction red baselines captured.
- [x] Deterministic fixture implemented; optional source-reference extraction skipped.
- [x] Independent QA/rerun + Plan 14 handoff done.

## Discoveries

- Workflow artefacts need exact seven-day API interval + signed publication envelope.
- Source collision/extraction checks must keep all prod values inside source boundary.
- Package 1 uses authored synthetic/reference JSON only; optional source extraction not run.
- App CI builds, verifies and uploads seven-day QA SQLite artefacts as `UNTRUSTED-UNMERGED`.
  Trusted publication needs protected-ref/SHA controls and stays in Plan 14.
- Rich operational demo rows were not part of the completed foundation slice. Plan
  17 owns release-blocking synthetic members, families, sevadars, assignments,
  waitlist and rotation fixtures.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Split identifier/QR work to Plan 15. | Different approval + schema blockers. | Plan 05 owns fixtures only. |
| 2026-07-27 | Plan 14 alone publishes release assets. | Release trust differs from QA workflow artefacts. | Plan 05 hands off verified inputs/envelope. |

## Non-goals

- Identifier/QR/card/media schema or workflows.
- Runtime/toolchain locks (Plan 00), release assets/signing (Plan 14).
- Prod/customer people, contacts, credentials, attendance, uploads.

## Context and Contracts

- Plan 00 gives locked runtime/test-isolation baseline; Plan 11 gives target paths.
- Plan 05 owns fixture seed defs, CLI/reset, QA build/publisher/verifier, optional source-boundary extraction. Nothing else.
- Generated DB/uploads/WAL/SHM never enter Git. Outbound integrations off.
- Reference seeds for mapped catalogues consume Plan 02's same approved non-sensitive
  legacy-code mapping CSV/JSON. Validate schema/version/digest; never redefine mapping.
- Inner build manifest sits in archive; signed publication envelope binds archive, trust class, producer/event/ref and API creation/expiry.

## Ordered Packages

### Package 1: Deterministic Fixture and QA Artefact

Prerequisite: approved Decision 004/spec 15 + Plans 00/11. Allowed:
`apps/backend/app/cli/`, `apps/backend/fixtures/`, fixture tests,
`.github/workflows/app-ci.yml`, `scripts/build_qa_fixture.py`,
`scripts/verify_qa_fixture.py`, fixture runbook.
No-touch domain models except reviewed idempotent reference seed migration; no release
workflow. First red: `uv run --env-file .env.test pytest app/tests/test_fixtures.py -q`
fails empty-state/idempotence/demo-marker/PII cases; workflow fixture tests fail stale
SHA, wrong trust class/producer, shared cache, non-seven-day expiry. Handoff:
archive, inner manifest, signed envelope, verifier/access evidence.

### Package 2: Optional Source Reference Extraction

Prerequisite: explicit Product/Security approval. Allowed: source-boundary read-only
extractor, encrypted quarantine, sanitised fixture, tests. No source mutation,
CI/Git upload, unsanitised export. First red: allowlist/PII/FK-closure/probing tests.
Checker takes reserved candidates only, exports signed pass token; failures/count
stay internal. Quarantine encrypted, audited, least privilege, max 30 days then
destruction evidence. Handoff: approved sanitised seed, or skipped record using synthetic fallback.

## Concrete Steps

1. Approve fixture classes/source allowlist; create branch + red baselines; set `Active`.
2. Build migrated empty DB, deterministic seeds, durable demo guard, manifests.
3. Add isolated base-controlled publisher + exact seven-day envelope verification.
4. Run optional extraction only after approval; destroy quarantine after review.
5. Hand verified fixture archive/manifest/envelope to Plan 14; run independent QA/rerun.

## Validation

- Guard: `uv run --env-file .env.test python -m app.cli verify-test-database` proves
  disposable SQLite, rejects dev `db.sqlite3`.
- Fixture: set `QA_DATABASE_URL=sqlite:///$RUNNER_TEMP/sims-qa.db`; pass
  `DATABASE_URL="$QA_DATABASE_URL"` to every reset/migration/seed/test command:
  `DATABASE_URL="$QA_DATABASE_URL" uv run --env-file .env.test python -m app.cli
  db reset --profile qa`, `DATABASE_URL="$QA_DATABASE_URL" uv run --env-file
  .env.test alembic upgrade head`, equivalent env-prefixed `seed reference`, `seed
  demo`, `pytest app/tests/test_fixtures.py -q`. Every command asserts same path;
  repeated counts/IDs/digests equal, zero PII/contact collision.
- Archive: `uv run python scripts/build_qa_fixture.py --database
  "$RUNNER_TEMP/sims-qa.db" --output "$RUNNER_TEMP/sims-qa-<sha>.zip"
  --manifest "$RUNNER_TEMP/build-manifest.json"`; expect <=100 MiB compressed,
  <=500 MiB expanded, no WAL/SHM/upload/residue entries.
- App CI marks workflow artefacts `UNTRUSTED-UNMERGED`. Trusted publisher controls
  for protected branch/tag, SHA ancestry and RC release use stay in Plan 14.
- Verifier: `uv run python scripts/verify_qa_fixture.py <archive> <manifest>
  <publication-envelope>`; allowed trust class/producer, source SHA, inner/archive
  digests and exact seven-day interval pass.
- Broader: Plan 00 backend/Compose gates; authorised + denied tester downloads.
- Mapping parity: Plan 02 migration and reference seeder resolve identical sample
  legacy codes through one artefact; unknown/invalid values fail both paths.

## Recovery

Delete/rebuild local/workflow DB from migrations/seeds. Stop publication on leak or
trust mismatch; preserve logs, remove available artefact, rotate credentials, notify
Security/Privacy. Downloaded copies not revocable. Never patch immutable DB or
replace RC asset; Plan 14 withdraws compromised release, creates new RC.

## Artefacts and Interfaces

Seeds, source policy/pass token, fixture archive, inner manifest, publication
envelope, workflow/verifier results, access/expiry evidence, quarantine destruction.

## Final Evidence

- Implemented deterministic fixture inputs under `apps/backend/fixtures/`, seed/reset CLI, durable demo marker migration/model and production startup guard.
- Implemented `scripts/build_qa_fixture.py` and `scripts/verify_qa_fixture.py` for archive, manifest, envelope, digest, trust-class, size and exact seven-day expiry checks.
- Local rerun passed empty DB reset, Alembic upgrade, reference seed, demo seed, archive build and verifier with `UNTRUSTED-UNMERGED` envelope.
- CI uploads untrusted `sims-qa-sqlite-<sha>` with `retention-days: 7`; Plan 14 owns trusted main/RC/release fixture publication and release signing.
- Optional source extraction not run; no source DB, people, credentials, attendance, uploads or operational records entered the fixture.
- Follow-up: Plan 17 must add reviewed operational synthetic rows before release;
  generated SQLite remains rebuildable output, not a copied source file.
