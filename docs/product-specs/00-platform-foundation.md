# Platform Foundation and Quality Gates

Status: Approved
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA, Product
Last reviewed: 2026-07-29
Approval evidence: User approved Spec 00 with Plans 16/17/18 and Decisions 003/016 on 2026-07-29.
Primary scope label: reliability
Secondary scope labels: security
Domain labels: toolchain, CI, tests, contracts, release
Target phase: Before more feature expansion
Authority: `decisions/002-database-and-local-deployment.md`,
`decisions/007-python-uv-runtime.md`,
`decisions/023-stable-dependency-baseline-and-upgrade-governance.md`

## Outcome

SIMS get reproducible local setup, isolated tests, consistent packaging, documented API contracts, migration checks, security-reviewed stable dependency baseline, independent QA gates.

## Authority

- Accepted runtime-profile contract: Decision 002.
- Runtime/tool migration accepted under Decisions 007 and 023.
- Plan 18 may implement testing/quality-gate work package by package; desktop,
  browser and release claims still need their owning plan evidence.

## Implementation Status

- Baseline observation, unverified for approval: partial Poetry lock/build setup,
  backend test config, Compose SQLite runtime, basic lint/test commands. Plan 00
  Package 1 must attach exact command evidence.
- Specified, not built: approved stable dependency baseline, uv/Hatchling migration, exact runtime/tool pins, CI scan gates, frontend type/test gates, signed offline release bundles.
- Known gap: current manifests, lock generator, Docker tool version, proposed uv/Hatchling direction not yet one consistent reproducible toolchain.

## Scope

- Align Python package manager, lockfile, build backend, Docker, CI.
- Audit direct/transitive packages, pick supported stable/LTS runtime lines before locking toolchain versions.
- Define recurring security, patch, minor, major dependency upgrade paths with owners, evidence, exceptions, rollback.
- Add backend and frontend exact commands.
- Add isolated database test config.
- Add OpenAPI/client contract drift checks.
- Add warning-as-error lint/type/test gates.
- Add frontend unit and critical browser test foundation.
- Add authoritative app version/build metadata and user-visible version display.

## Contracts

- Tests fail if development database URL loaded.
- Test config loads before application factory/import.
- Every required local service declared in Compose.
- Lockfile, Dockerfile, CI use identical tool versions.
- Runtime baselines use supported stable lines; LTS only for runtimes whose upstream publishes LTS channel. Libraries use maintained stable versions, not unreviewed floating ranges.
- Direct dependency versions exact in approved manifests. Fully resolved lockfiles committed with integrity hashes.
- Critical/high advisories fixed or have approved time-boxed exception. Expired exceptions fail quality gates.
- Dependency updates need reproducible locks, release/advisory review, test evidence, SBOM/licence review, rollback evidence.
- Generated OpenAPI/types regenerated and reviewed with API changes.
- CI cannot hide warnings, skipped tests, failed cleanup.
- Secrets and customer data never enter fixtures or logs.
- UI/API version come from same release metadata. Frontend-only constants cannot report version different from backend/package.

## Acceptance

- [ ] Fresh checkout reach backend/frontend testable state through documented commands.
- [ ] Current dependency inventory records package, direct/transitive status, runtime support window, licence, advisory state, owner, upgrade path.
- [ ] Supported stable/LTS baseline records exact Python, Node/npm, uv, build-tool, Docker versions plus support end dates before locks generated.
- [ ] Exact tool versions asserted in project metadata, Docker, CI. Lock generator versions and lock hashes recorded with each baseline.
- [ ] Backend uses `uv sync --locked`/`uv run --locked`; frontend uses `npm ci`; CI fails on lock drift or tool-version mismatch, not silently resolve newer packages.
- [ ] Baseline audit has zero unreviewed critical/high findings. Every remaining advisory has owner, mitigation, expiry.
- [ ] Clean environments reproduce identical dependency graph within each supported
  OS/architecture/database target tuple. Cross-tuple marker/profile differences
  are recorded and approved.
- [ ] Backend migration tests run against disposable isolated SQLite database, `.env.test` loaded before app import, no development database access.
- [ ] MySQL passes fresh migration and smoke tests before any hosted compatibility claim. PostgreSQL not a retained project profile.
- [ ] Ruff, formatting, type checking, ESLint, Prettier pass.
- [ ] Frontend unit/component test command exists.
- [ ] Critical login and one centre-scoped workflow have browser evidence.
- [ ] Authenticated users can identify app version and build identifier from UI. Value matches release artefact metadata.
- [ ] CI runs every applicable gate on pull requests.
- [ ] Offline centres get signed versioned bundles with manifest, SBOM, migration, health-check, rollback evidence. No centre runs package managers or needs outbound internet for normal operation.
- [ ] Dependency monitoring central weekly. Planned centre updates quarterly by default. Critical/high emergency bundles have out-of-band path and documented pilot/rollback process.

## Test First

- Baseline current failing lint and missing-test gates.
- Run npm audit, pip-audit/OSV, image/dependency scans without auto-fixing. Record findings and dispositions before changing versions.
- Add validator tests for missing lockfile, wrong command, dev DB URL, untracked generated output, absent workflow jobs.
- Add one intentional schema drift and one authz regression to prove gates fail.

## Implementation Plan

1. `docs/decisions/023...`: inventory packages, pick stable/LTS baseline, review advisories, approve upgrade governance.
2. `apps/backend/pyproject.toml`, lockfile, Dockerfile, Compose: align tools.
3. `apps/backend/app/tests`: load test config before imports.
4. `apps/frontend/package.json`: add typecheck, format, test scripts.
5. `.github/workflows`: add backend/frontend/dependency contract gates.
6. `scripts/validate-docs`: add heading/status/authority/coverage validator with failing fixtures. Wire into pull-request CI.
7. `sims-docs`: publish exact commands, support windows, evidence templates.

Paths above are target-monorepo paths. Before approved cutover, use matching source-repository paths without changing repository authority.

## Verification

- Planned monorepo root: `uv run python scripts/validate_docs.py docs`; zero missing
  metadata/headings/links/coverage for Review/Approved artefacts.
- `apps/backend`: `uv sync --locked`, `uv run --locked pytest`,
  `uv run --locked ruff check .`, `uv run --locked mypy app`; zero failures,
  warnings or unexpected skips; disposable DB removed.
- `apps/frontend`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`; lock unchanged, zero warnings/failures.
- Monorepo root: `docker compose config`, `docker compose build`; declared services,
  health checks and immutable inputs resolve.
- Contract: generate OpenAPI/client to clean tree; any diff must be committed with
  source change.
- Runtime: fresh SQLite local profile and approved MySQL compatibility target.
- Independent QA: real cookie login plus one denied cross-centre workflow.

## Recovery

Stop after first failed package. Remove partial lock/build/test DB outputs, restore
prior manifests/workflows from reviewed diff and rerun previous clean commands.
Never hand-edit lockfiles. Failed CI rollout restores prior workflow SHA and proves
old gate still runs. No quality exception permanent.

## Final Evidence

Approved target matrix, exact commands/results, lock/image/action SHAs, scanner reports, docs-conformance report, QA disposition, changed files, skipped checks, residual risks, rollback evidence.
