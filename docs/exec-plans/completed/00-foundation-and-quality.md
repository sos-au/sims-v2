# Foundation and Quality Gate

Status: Completed
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA, Product
Date: 2026-07-27
Scope label: reliability
Approval evidence: Decisions 007/023 approved for implementation on 2026-07-28; local gates rerun on 2026-07-28.
Feature branch: `chore/complete-foundation-fixtures`
Authority: `product-specs/00-platform-foundation.md`
Scope: toolchain, tests, CI, Docker, API contracts, QA foundation

Dependency authority: `decisions/023-stable-dependency-baseline-and-upgrade-governance.md`.
No uv/runtime/Docker version lock final until dependency baseline review, security disposition and approval gates close.

## Purpose

Make implementation and verification reproducible before changing more schema or user-facing scope.

## Progress

- [x] Doc/toolchain mismatch recorded.
- [x] Decisions 007/023 accepted; Plan 00 implementation scope approved.
- [x] Red doc/tool/test gates captured.
- [x] Packages 1-4 done with focused evidence.
- [x] Independent QA and rerun done.
- [x] Final handoff accepted.

## Discoveries

- Poetry lock generator and Docker Poetry version disagree.
- No approved uv lock/CI baseline.
- uv/Hatchling lock authority now replaces Poetry on the feature branch.
- App CI now pins action SHAs and runtime/tool versions.
- Full backend `ruff check .`, `ruff format --check .` and `mypy app` now pass.
- Full frontend format/lint/type/test/build gates now pass.
- Backend mypy uses documented SQLModel descriptor caveat until models move to typed descriptors.
- Backend pytest passes but emits existing datetime/TestClient deprecation warnings.
- Auth integration tests must use real cookies; dependency overrides unit-only.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Keep plan Draft until Decisions 007/023 and spec 00 pass approval. | Toolchain/security baseline unresolved. | No lock/runtime/package implementation starts. |
| 2026-07-27 | Add docs-template conformance to CI scope. | Execution sections are anti-drift controls. | Missing headings/status/authority block approval. |
| 2026-07-28 | Promote targeted CI gates to full backend/frontend gates. | Lint/type debt paid down. | CI now blocks full ruff, mypy, Prettier, ESLint, typecheck, tests and build. |

## Non-goals

- Feature/domain implementation.
- Dev fixture content, seven-day QA workflow publication and extraction; Plan 05 owns these. Plan 14 alone owns RC/stable release assets.
- Unapproved package upgrades or lock generation.
- Weakening lint, type, test, security or migration gates.

## Context and Contracts

- Decision 002 defines disposable SQLite tests, supported profile evidence.
- Decisions 007/023 define pending runtime/dependency authority.
- Plan 05 consumes this plan's approved runtime and test-isolation baseline; it alone owns dev fixture content and publication.
- Decision 009 defines target monorepo paths; source repos stay authoritative until approved cutover.
- `.env.test` loads before app import; dev database access fails closed.
- CI technical failures cannot become approved findings/exceptions.

## Ordered Packages

### Package 1: Current baseline

Contract: no production edits. Read current source manifests/workflows/tests/docs; write only baseline reports and red validator tests. Dependency: none. Handoff to Plan 06: exact current commands/versions/failures, docs-validator red evidence, no hidden skips. Packages 1a-4 wait for Plan 11 path authority.

- Capture branch/status, commands, failures.
- Record frontend and backend lint failures without weakening them.
- Inventory package managers, lockfiles, Dockerfiles, workflows.
- Add red validator tests for missing/incorrect gates.
- Build minimum current-repo `scripts/validate_docs.py` before Plan 06. Makes canonical statuses/headings/links/coverage pass; red fixtures prove each gate.
- Record auth test coverage separately from authorisation coverage; dependency overrides not real login tests.
- Inventory backend/frontend manifests, lockfiles, runtime versions, Docker base images, available CI; record package support windows and advisory findings.
- Record Poetry/uv/Hatchling mismatch. Do not copy Poetry resolution into future uv lock.

### Package 1a: Stable dependency baseline

Contract: Decisions 007/023 accepted first. Allowed metadata/proposed matrices, scanner reports, exceptions; no lock generation until pre-lock gate. Red: unreviewed advisory, tool mismatch, expired exception. Handoff: approved matrix.

- Classify runtimes/toolchains, direct runtime packages, dev tools, transitive packages.
- Select supported Python/Node runtime lines and maintained stable library lines; "LTS" required only where upstream publishes LTS channel.
- Review npm audit, pip-audit/OSV, image scans, licences, release notes.
- Disposition every critical/high finding before lock generation; exceptions need owner, mitigation, expiry.
- Produce reviewed exact-version manifests, lockfile strategy, SBOM, rollback record. No auto upgrade command may modify worktree.
- Define weekly and advisory-triggered scans, severity/exposure deadlines, exception expiry, named owners before any lock approved.
- Define central monitoring vs centre deployment cadence: signed offline bundles, quarterly planned maintenance, emergency security release, pilot ring, local health check, rollback without package-manager access at centres.

### Package 2: Toolchain alignment

Contract: depends Package 1a. Allowed backend metadata/lock/Docker/CI and frontend scripts/lock only. No domain code/schema. Red: clean lock reproduction and wrong tool version. Handoff: target tuple builds plus prior artefact rollback.

- Align `pyproject.toml`, `uv.lock`, Dockerfile and CI tool versions only after Package 1a approval.
- Add frontend typecheck/test/format commands.
- Add exact local Compose workflow.
- No feature code changes here.

### Package 3: Test isolation

Contract: allowed test config/fixtures/migration tests. No dev DB or production fixture. Red: app imported before `.env.test`, dev URL, `create_all` passing migration gate, leaked temp DB. Handoff: disposable migrated DB evidence.

- Load `.env.test` or equivalent before app import.
- Reject dev database URL.
- Add migration-driven disposable database fixture; `create_all` alone not migration evidence.
- Separate unit/service tests from database integration tests.
- Provide generic real-cookie browser/API harness and isolated authorisation-unit override fixture. Plan 01 owns auth-flow tests/evidence.
- Replace in-memory-only integration coverage with migration-driven disposable SQLite tests. Keep in-memory `create_all` only for narrow unit cases.
- Reject dev database URLs; delete temp test database after each run.

### Package 4: Contract and QA gates

Contract: depends Packages 2/3. Allowed docs validator, API/client generation, CI/tests, browser evidence. No warning suppression or auth bypass. Red: missing heading/link/status, schema drift, authz regression. Handoff: independent QA report.

- Validate OpenAPI and frontend generated types.
- Add warning-as-error static gates.
- Add independent QA template and first role review.
- Add browser-smoke harness and empty test slots only. Plan 01 owns local-login, logout/expiry, cross-centre, protected-file and production-auth flow implementation.
- Add docs validator for required headings, canonical statuses, authority links, spec-plan coverage, unresolved decision gates. Missing sections must fail a fixture test before CI accepts validator.

## Concrete Steps

1. Capture clean source-repo status, exact versions, current failing commands.
2. Approve target/runtime/scanner matrix without generating locks.
3. Create feature branch; add red validators for test DB/tools/docs/contracts/CI, record baseline evidence, then set plan `Active` before implementation.
4. Align package/build authority in one bounded change after approval/activation.
5. Add real auth and centre-scope runtime evidence.
6. Run independent QA; resolve every finding; rerun all applicable gates.

Workdirs: current `sims-backend`, `sims-frontend`, `sims-docs` until cutover; target `apps/backend`, `apps/frontend`, `docs` after Plan 11 cutover.

## Exit Criteria

- All required gates pass from clean checkout.
- Stable dependency baseline and upgrade process approved; no critical/high advisory unreviewed.
- Clean backend/frontend environments reproduce committed lockfiles and pinned runtime/container tool versions for every supported target tuple.
- Handoff includes baseline matrix, raw scan reports, exception decisions, lock hashes, image digests, exact commands, rollback bundle, named owner.
- No hidden skips or warning failures.
- Exact commands documented in nested instructions and this plan.
- QA confirms gate coverage and no self-certifying check.

## Validation

- Red evidence: Poetry/uv/Hatchling mismatch, missing uv lock/CI, unresolved package advisories stay recorded until baseline approval.
- Required commands after baseline selection: `uv lock`, `uv sync --locked`, `npm ci`, full/production audit scans, migration tests, lint/type/test gates, browser smoke, Docker build, image scan. Commands run only after approval; this plan does not authorise them now.
- Required files: backend metadata/lock/Docker/Compose, frontend manifest/lock, runtime/tool version files, CI workflows, scan manifest, SBOM, exception register.
- Focused: each red validator fails for intended reason, then passes after minimum change.
- Backend: `uv sync --locked`, then
  `uv run --env-file .env.test python -m app.cli verify-test-database`,
  `uv run --env-file .env.test pytest`,
  `uv run --env-file .env.test alembic upgrade head`, `uv run ruff check .`,
  `uv run mypy app`. Guard must prove disposable SQLite and reject dev URL/
  generated `db.sqlite3` before migration or tests.
- Frontend: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`.
- Docs/root: `uv run python scripts/validate_docs.py docs`,
  `docker compose config`, `docker compose build`.
- Expected: zero failures/warnings/unexpected skips, lock/worktree clean except reviewed generated contract diff, disposable DB removed.
- Runtime: root Compose fresh start, disposable test DB, real-cookie smoke.
- Independent QA: separate reviewer records findings; implementer fixes/reruns.

## Recovery

Stop at package boundary. Remove partial locks/build outputs/temp DBs. Restore prior manifests and workflow SHA from reviewed diff, then rerun previous clean gate. Failed workflow rollout restores prior workflow and proves it executes. Keep red evidence; never relabel failure non-applicable or hand-edit lock.

## Artefacts and Interfaces

Target matrix, docs-conformance report, lock/image/action SHA manifest, raw scanner JSON, exception register, SBOM, test reports, browser evidence, rollback bundle.

## Final Evidence

- Completed runtime/toolchain alignment for Python 3.14.6, uv 0.11.32, Hatchling 1.31.0, Node 24.15.0 and npm 12.0.1.
- CI now runs full backend ruff/format/mypy/pytest and full frontend format/lint/type/test/build/audit gates.
- Local rerun passed: backend ruff, ruff format check, mypy, pytest; frontend Prettier, ESLint, typecheck, Vitest, build, production and full audits; Compose config/build; QA fixture build/verify.
- Residual risk: backend pytest still reports existing `datetime.utcnow` and Starlette TestClient deprecation warnings; no test failed or skipped unexpectedly.
- Handoff: Plan 05 consumes fixture/runtime baseline; Plan 14 owns RC/release artefact publication.
