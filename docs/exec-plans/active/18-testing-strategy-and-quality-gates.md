# Testing Strategy and Quality Gates

Status: Active
Owner: Lead developer
Approvers: Architecture, Platform, Security, Product, QA
Date: 2026-07-28
Authority/spec: [Spec 00](../../product-specs/00-platform-foundation.md),
[Decision 002](../../decisions/002-database-and-local-deployment.md),
[Decision 003](../../decisions/003-v1-parity-and-v2-enhancements.md),
[Decision 023](../../decisions/023-stable-dependency-baseline-and-upgrade-governance.md),
[Delivery method](../../README.md#delivery-method)
Scope label: reliability/security
Approval evidence: User approved Plan 18 with Spec 00 and Decisions 003/016 on 2026-07-29.
Supersedes:
Superseded by:
Feature branch: test/plan-18-browser-runtime-harness

## Purpose

Establish one enforceable testing strategy for SIMS. Every behaviour change must
carry proportionate test-first evidence, every pull request must run applicable
merge gates, and every release claim must be backed by integration, runtime and
independent QA evidence. Add coverage and mutation testing as defect-detection
tools without treating percentages as proof of correctness.

## Progress

- [x] Baseline inventory and known gate contradictions recorded on an immutable SHA.
- [x] Spec 00 approved and Decision 003 accepted. Decision 002 remains the accepted
  runtime-profile authority; separate full profile evidence stays with owning plans.
- [x] Product, Architecture, Platform, Security and QA approve the risk-based test policy.
- [x] Backend test isolation and test-layer classification implemented.
- [x] API contract, frontend component and generic browser/runtime harnesses
  implemented with Plan 16/17 handoffs recorded.
- [x] Warnings and xfails fail the backend test gate; CI skips fail the backend job.
- [x] Initial backend/frontend coverage baselines and version-controlled floors
  recorded in `evidence/testing/plan-18-coverage-baseline-d6536ea/`.
- [x] Mutation-engine compatibility attempt recorded in
  `evidence/testing/plan-18-mutation-pilot-233ce8d/`; mutmut was rejected after
  fail-closed Python 3.14 subprocess segfaults.
- [x] Second mutation-engine compatibility attempt recorded in
  `evidence/testing/plan-18-mutation-pilot-a0632a5/`; mutmut 3.7.0 was rejected
  after all 224 single-worker mutant processes segfaulted during SQLite setup.
- [x] Current-main core CI and residual-risk record captured in
  `evidence/testing/plan-18-current-target-eff5d18/`; this is not final
  independent QA approval.
- [x] Backend/frontend dependency exports, pip-audit, npm audit and CycloneDX
  baseline recorded in `evidence/testing/plan-18-supply-chain-b0d79d9/`; OSV,
  Trivy, licence and exception gates remain open.
- [x] Digest-pinned OSV `2.4.0` identity and lock/export scans recorded in
  `evidence/testing/plan-18-scanner-baseline-33d671c/`; Trivy identity was
  asserted, but source/image scanning remains open. Decision 023 still names
  `2.2.4` as its candidate assertion and needs an authority update.
- [x] OpenAPI JSON and full TypeScript contract generation now use separate
  pinned checks; frontend API aliases consume generated component schemas and
  the rotation board response has an explicit backend response model.
- [ ] Mutation exception approval recorded in
  `evidence/testing/plan-18-mutation-exception-172f373/`; mutmut remains
  fail-closed and Package 5 remains open until Security and QA approve.
- [ ] Coverage baselines and non-decreasing ratchets approved.
- [ ] Targeted mutation pilot completed and surviving mutants dispositioned.
- [ ] Pull-request, scheduled and release quality gates implemented.
- [ ] Independent QA and full rerun complete on one immutable target.

## QA Review

- [x] Independent QA executed against `316efd0a277c68589111aa85ea6a69a0b7a7ce35`.
- [x] User accepted the historical direct-main governance exception on 2026-08-01;
  subsequent work uses short-lived branches, pull requests and green CI, including
  PRs #27-#30. This closes governance finding `P1` for historical target only.
- [ ] Final QA passed; review failed on Packages 5-6, supply-chain,
  generated-contract authority, current-SHA evidence and governance gates.
- Report: [`docs/role-reviews/plan-18-316efd0a277c68589111aa85ea6a69a0b7a7ce35.md`](../../role-reviews/plan-18-316efd0a277c68589111aa85ea6a69a0b7a7ce35.md).

Plan remains active. Do not move to `completed/` until findings are corrected
and QA reruns against a new immutable target.

Unchecked items remain planned until linked evidence exists.

## Discoveries

- Current pull-request CI runs backend lint, format, mypy and pytest; frontend
  dependency audit, lint, typecheck, Vitest, format and build; documentation
  validation, Compose validation/build and QA fixture verification.
- Current pytest fixtures use in-memory SQLite plus `SQLModel.metadata.create_all`.
  That is suitable only for narrow unit tests and does not satisfy Decision 002's
  migration-driven disposable-file integration contract.
- Backend tests mix service, authorisation-unit and API integration concerns under
  one unmarked test path. Frontend has one pure utility test and no component,
  accessibility or browser suite.
- OpenAPI is available at runtime, but generated client/type drift is not checked.
  Frontend API types are manually mirrored.
- No tracked coverage threshold, coverage report, mutation runner, mutation score,
  test-result artefact or unexpected-skip gate exists.
- Existing plans request red tests, browser evidence and regression coverage for
  selected domains. No cross-repository policy defines test layers, ownership,
  merge requirements, exceptions or release regression scope.
- GitHub branch protection is unavailable on the current private-repository plan.
  Pull requests and green CI are governance controls until provider-enforced
  required checks become available.
- Package 1 baseline evidence is recorded under
  `evidence/testing/plan-18-baseline-941002f/` for immutable target SHA
  `941002f76f6ec4ff23834192b78b7d3fdebde829`. Known gaps: pytest markers not
  declared, pytest strict markers not enabled, integration tests still use
  `SQLModel.metadata.create_all`, and frontend component test command absent.
- Package 2 evidence is recorded under
  `evidence/testing/plan-18-backend-isolation-45e29d5/`. Unit and integration marker
  commands pass with strict marker/config enforcement. Existing deprecation warnings
  remain visible and unsuppressed; resolving them would touch runtime/dependency scope
  outside Package 2.
- Package 3 evidence is recorded under
  `evidence/testing/plan-18-contract-frontend-c4b5fb7/`. Deterministic OpenAPI drift
  check and frontend unit/component commands pass. Browser harness remains Package 4
  and is blocked until Plan 16 and Plan 17 provide reciprocal handoffs.
- Plan 16 handed generic browser runner ownership to Plan 18 in
  `evidence/testing/plan-16-browser-runner-handoff-1c371c7/`. Plan 16 keeps auth
  scenario ownership and release evidence.
- Plan 17 supplied the reviewed seed command and QA manifest handoff in
  `evidence/fixtures/plan-17-operational-fixtures-41cfb15/`, unblocking Package 4.
- Package 4 evidence is recorded under
  `evidence/testing/plan-18-browser-runtime-e91848f/`. The generic Playwright
  harness boots migrated/seeded Compose, probes backend health, checks public sign-
  in accessibility, loads the authenticated shell on desktop/mobile, uploads bounded
  browser artefacts in CI and verifies Compose process/volume cleanup.

## Previous Answer Review

- Correct: SIMS already documents a test-first delivery method and recurring pull-
  request CI gates.
- Correct with limitation: specs and plans ask for red/green commands, regression
  evidence and QA, but the current documentation validator does not enforce those
  details yet.
- Correct with limitation: regression coverage is expected for retained v1 outcomes,
  dependency updates and domain plans, but no repository-wide regression registry or
  marker policy exists.
- Correct: coverage thresholds and mutation testing are not configured today.
- Correction: branch protection is not provider-enforced on the current private
  GitHub plan, so pre-merge checks are governance controls until required checks can
  be configured.
- Correction: current backend pytest does not yet satisfy Decision 002 integration
  evidence because it uses in-memory `create_all`; migrated disposable SQLite tests
  must be added before database-profile claims are accepted.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-28 | Use one cross-cutting test policy; keep domain assertions in owning feature plans. | Shared harnesses and gates need one owner without duplicating business scope. | This plan owns taxonomy, infrastructure and enforcement; Plans 02-17 own feature acceptance tests. |
| 2026-07-28 | Measure coverage before setting numeric floors, then ratchet floors upwards or hold them. | An arbitrary high percentage can reward shallow tests and make current gaps invisible. | No floor may be lowered merely to merge; high-risk outcome matrices remain mandatory regardless of percentage. |
| 2026-07-28 | Introduce mutation testing first on bounded, high-risk backend decision logic. | Whole-repository mutation on every pull request would be slow and noisy before test foundations mature. | Changed critical modules run targeted mutation gates; the declared critical set runs on schedule and before release. |
| 2026-07-28 | Keep core pull-request gates additive rather than relying on path filters to remove them. | Contract, migration and cross-stack effects are easy to misclassify. | Path classification may add specialised jobs, but must not skip the stable core suite until evidence supports safe optimisation. |
| 2026-07-28 | Treat retries as diagnosis, not a passing result. | Automatic retry can hide nondeterminism and false confidence. | A flaky first result fails the gate until fixed or placed under an approved, expiring quarantine that does not satisfy release acceptance. |
| 2026-07-29 | Complete Package 1 baseline inventory. | Read-only inventory can proceed before enforcement packages. | Evidence records current test/route/workflow gaps without changing runtime or test behaviour. |
| 2026-07-29 | Complete Package 2 backend isolation. | Real-cookie integration tests need migrated disposable SQLite while unit and authorisation-unit tests remain narrow. | Pytest markers are strict; integration fixtures run Alembic against temporary SQLite and delete sidecars. |
| 2026-07-29 | Complete contract and component foundation; defer browser harness. | Package 3 is independent, but Package 4 explicitly requires Plan 16/17 handoffs. | Contract drift and frontend component commands are available; browser work remains blocked. |
| 2026-07-29 | Accept Plan 16 generic browser-runner handoff. | Runner plumbing can be shared without moving auth scenario ownership out of Plan 16. | Package 4 still waits for Plan 17 seed command/manifest before activation. |
| 2026-07-29 | Accept Plan 17 seed command/manifest handoff. | Browser harness needs reviewed migrated fixture data without inventing its own fixture authority. | Package 4 may activate next and consume Plan 17's seed command and manifest. |
| 2026-07-29 | Complete Package 4 generic browser/runtime harness. | Browser evidence needs a reusable runner before owner-plan auth/domain scenarios are added. | Playwright boots seeded Compose on isolated ports, runs desktop/mobile generic probes and uploads artefacts; Plan 16 and domain plans still own auth, denial and workflow scenarios. |
| 2026-08-01 | Accept historical direct-main governance exception as one-time. | Provider branch protection is unavailable, and subsequent work uses pull requests with green CI. | Record PR/CI evidence for future merges; Packages 5-6, supply-chain, generated-contract, current-SHA and other QA findings remain open. |
| 2026-10-21 | Migrate one template SQLite per test session and give each integration test a backup-API copy. | 225 integration tests each ran 141 migrations; backend pytest took 19 min of a 35-min run. | Each test still gets its own file-backed database migrated from empty; per-test migration cost is removed. Migration tests that need a specific revision keep calling `_run_migrations` directly. |
| 2026-10-21 | Run backend pytest under `pytest-xdist -n auto`; cancel superseded runs per PR or branch; cache the pinned SQLite build; run frontend tests once, with coverage. | Actions minutes exhausted the monthly allowance. | Parallel-unsafe tests fail the gate rather than retry. Develop push runs still execute, but a newer push cancels the older run. |
| 2026-10-21 | Supersede the 2026-07-28 additive-gate entry: pull requests run only the core jobs whose input paths changed. Approved by the repository owner. | Minutes budget, with per-run timing evidence recorded in this log. | A `changes` job classifies paths; pushes and manual runs still run every job. A `ci-result` job fails when any job fails or classification fails. Misclassification risk is accepted; any change to `app-ci.yml` runs every job. |
| 2026-12-21 | Add a `deploy` job: `deploy/tests` run in a Debian 13.8 container when `deploy/`, the root `docker-compose.yml`, `apps/frontend/Dockerfile` or `app-ci.yml` change. Requested by the repository owner. | Debian 13.8 is the only supported production host, changes go to production without a staging host, and no job ran `deploy/tests`. | Each such run builds the Caddy runtime image for the redirect tests. The tests run on Debian's own `python3` and `python3-pytest`, not the pinned backend Python. |

## Non-goals

- Replacing Product, Security or QA acceptance with code-coverage percentages.
- Rewriting feature behaviour, schemas or domain services solely to suit a test tool.
- Reimplementing domain tests already owned by Plans 02-17.
- Running destructive, production-connected or production-data tests.
- Claiming MySQL, packaged desktop or offline release support before their owning
  plans provide migration, runtime, upgrade and recovery evidence.
- Adding a second API authority beside FastAPI request/response schemas and the
  generated OpenAPI contract.
- Permitting snapshots, broad mocks or dependency overrides to conceal incorrect
  authorisation, database or browser behaviour.

## Context and Contracts

### Ownership and Handoffs

- This plan owns test taxonomy, common fixtures, runner configuration, coverage and
  mutation policy, contract drift checks, browser harness, CI reporting and merge-
  gate rules.
- It does not supersede Plan 00 or Plan 05 retroactively. Existing quality gates,
  test-isolation evidence, fixture build jobs and fixture publication contracts stay
  authoritative until an approved package in this plan names the transferred files,
  jobs and reciprocal handoff.
- Each feature plan owns its happy path, validation, permission, centre isolation,
  failure atomicity, concurrency and regression assertions.
- Plan 12 owns database-profile claims, production-freeze integrity and migration/
  recovery scenarios. This plan supplies reusable migrated-database harnesses and
  CI lanes; owner plans supply their own migration recovery evidence before merge.
- Plan 16 owns authentication and privileged-assurance browser assertions. Plan 16
  hands generic browser runner ownership to this plan while retaining auth scenario
  and Security/QA evidence ownership.
- Plan 17 owns operational synthetic data. This plan consumes Plan 17's reviewed seed
  command and manifest handoff; it must not depend on Plan 17 demo-smoke completion
  or create a competing fixture authority.
- Plan 14 owns installer, upgrade, rollback, signing and release publication. It may
  consume only test artefacts tied to the exact release-candidate SHA and digest.
- Spec 00, Decision 002 and Decision 003 authority blockers are explicit approval
  gates. If those records are not approved/ratified before this plan moves to
  Review, they must be demoted to related evidence or this plan must narrow scope.

### Test-First Contract

- Behaviour changes start with a focused test or executable evaluation that fails
  for the intended reason. The pull request records the baseline command/result and
  the green command/result; CI cannot prove chronology by itself.
- Every defect fix adds a regression test that fails on the defective revision and
  passes after the fix. The test remains in the smallest stable suite that exercises
  the real fault boundary.
- Refactors begin with a green characterisation or existing acceptance suite and
  finish with the same observable behaviour. A contrived failing test is not needed
  when no contract changes.
- Documentation, build metadata and workflow-only changes use the relevant failing
  validator or dry run. Generated files use deterministic generation plus a clean-
  tree drift check.
- A test-first exception must name the reason, approver, compensating verification,
  owner and expiry. Spikes and manual-only evidence must not merge as production
  behaviour.
- Red and green evidence must use the same inputs and boundary. Changing the test to
  remove the failure requires review of whether implementation or expectation was
  wrong.

### Test Taxonomy

| Layer | Boundary and purpose | Required isolation | Normal cadence |
|---|---|---|---|
| Unit | Pure functions, validators and bounded service decisions | No network, filesystem, process or shared database; in-memory DB only when the unit is explicitly persistence-shaped | Developer loop and every pull request |
| Component | React component, hook and interaction behaviour | Deterministic DOM, controlled clock, mocked transport at the API boundary | Developer loop and every frontend pull request |
| Integration | Routes, services, adapters and transactions across real framework/database boundaries | Unique file-backed SQLite copied from a per-session template migrated from empty state; external APIs mocked only through approved wrappers | Every applicable pull request |
| Contract | OpenAPI validity, generated client/types and compatibility | Deterministic schema export and generation; clean-tree diff | Every API or frontend contract pull request, plus core CI |
| Migration/runtime | Fresh/upgrade migration, rollback or restore, constraints, Compose health, crash recovery, SQLite lock/busy-timeout and supported-profile behaviour | Disposable volumes/databases; exact image, runner, database and migration identity | Applicable pull requests, scheduled suite and release candidate |
| Browser/e2e | User-visible workflow through browser, frontend, API, cookie/session and database | Migrated and reviewed synthetic seed; no dependency overrides | Critical-path pull requests, scheduled suite and release candidate |
| Regression | Permanent test for a previously observed defect or retained v1 outcome | Runs in the lowest real layer that catches the fault | Every relevant suite run |
| Mutation | Measures whether tests reject controlled production-code faults | Bounded declared modules; no mutation of generated/vendor/test code | Changed critical modules, scheduled critical set and release candidate |

`unit`, `integration`, `contract`, `browser` and `runtime` identify execution
boundaries. `regression`, `security`, `migration` and domain labels identify intent
and may accompany one boundary label. Markers must be strict and documented; an
unknown marker fails collection.

### Common Test Rules

- Test configuration loads before application import. All integration databases use
  unique temporary paths, run Alembic from empty state, enable SQLite foreign keys
  and remove DB/WAL/SHM files after execution.
- The guard rejects development and generated `db.sqlite3` paths before migration
  or tests. Tests never rely on locally installed databases or services absent from
  Compose.
- Profile claims require the Decision 002 evidence set: fresh migration, upgrade,
  rollback or backup/restore, constraints, backup/export and restore rehearsal,
  SQLite lock/busy-timeout behaviour, crash recovery and real-MySQL migration/
  integration/restore evidence if MySQL remains advertised.
- Authentication integration and browser tests use real cookies and production-like
  dependencies. Current-user overrides stay confined to explicitly labelled
  authorisation-unit tests.
- Third-party calls are made through utility/service adapters with bounded timeouts.
  Tests replace those adapters; no CI test contacts a live third party.
- Tests control clock, randomness, locale and stable IDs where those values affect
  results. Concurrency tests use bounded workers and deterministic completion rules.
- Every test asserts an observable outcome. Broad snapshots need a named contract
  and reviewer; snapshot updates without semantic review fail acceptance.
- Warnings, collection errors, unknown markers, unexpected skips/xfails, leaked
  processes, dirty generated contracts and failed cleanup fail CI.
- An expected skip or xfail needs issue, reason, owner and expiry. Expired entries
  fail. Quarantined tests stay visible and do not count as release evidence.
- A failed test must not be made green by increasing a timeout or adding retries
  without root-cause evidence.

### Coverage Policy

- Measure backend line and branch coverage and frontend line, branch, function and
  statement coverage. Publish machine-readable and browsable reports by package.
- Capture the first trustworthy baseline only after tests are classified and test
  collection is stable. Generated code, migrations, test helpers and deliberate
  adapter stubs may be excluded only through reviewed configuration with reasons.
- Set global and package floors from the approved baseline. Store floors in version
  control and raise them as meaningful tests land. A pull request must not lower a
  floor or reduce changed-code coverage without an approved, expiring exception.
- Every new or materially changed production path needs direct test execution.
  Critical auth, authorisation, centre-scope, audit, migration, reconciliation and
  rotation decisions require complete acceptance-outcome mapping even when numeric
  coverage already passes.
- Coverage reports count executed code, not assertion quality. Mutation results,
  negative tests and boundary reviews remain separate gates.
- Threshold selection, exclusions and each floor change require QA review. Package 1
  approves methodology and ownership only; numeric floors are set after Package 5
  captures trustworthy reports from classified tests and approved tooling.

### Mutation Policy

- Pilot one Python mutation engine only after compatibility is proven against the
  pinned Python, pytest and coverage stack under Decision 023. Pin tool/version and
  record command, seed, timeout and operator classifications.
- Initial critical targets are pure/service decision logic for authentication,
  permission resolution and centre scoping. Audit, migration/reconciliation,
  waitlist and rotation join after their owning implementations and tests stabilise.
- Classify every non-killed mutation as survived, equivalent, uncovered, timeout or
  tool error. Equivalent mutations need reviewer evidence; timeout and tool errors
  fail closed rather than improving the score.
- No high-risk surviving mutation may remain in a changed critical decision path.
  The aggregate killed-mutant floor for each declared target is ratcheted and must
  not decrease without an approved, expiring exception.
- Pull requests run bounded mutation selection for changed critical targets.
  Scheduled CI runs the full declared critical set. Release candidates require a
  current full report tied to the candidate SHA.
- Frontend mutation testing starts only after meaningful component and API-client
  coverage exists. Its tool and target set require a separate baseline within this
  plan; do not install a frontend mutator merely to produce a score.

### Dependency and Supply-Chain Test Policy

- Dependency gates follow Decision 023. Audit installs run `npm ci --ignore-scripts`
  first in a secretless job, followed by pinned npm audit, backend export, pip-audit,
  OSV and Trivy/source-image scans with raw JSON reports.
- Script-enabled installs, builds and tests run only after the audit/scanner setup is
  complete, in isolated jobs without publication, signing or production secrets.
- Scanner non-zero status is not hidden. Exception-aware gates fail closed when a
  finding lacks an approved owner, package/version identity, target tuple/profile,
  lock or image digest and expiry.
- SBOM, licence and provenance reports are release inputs. A missing, stale or
  mismatched report blocks release-candidate acceptance.

### Merge and Release Policy

| Change class | Required before merge to `main` |
|---|---|
| Every pull request | Docs validation, lock/install reproducibility, lint, format, typecheck, core backend/frontend tests, build, Compose config/build, no unexpected skips/warnings and independent review proportionate to risk |
| Dependency, image or lock change | Decision 023 scanner sequence with scriptless audit install, pinned backend/frontend advisory scans, SBOM/licence and exception gates before script-enabled build/test jobs |
| Backend behaviour | Focused red/green evidence, unit/service tests, migrated SQLite integration/API suite, contract drift gate and regression test for defects |
| Frontend behaviour | Focused unit/component tests, accessibility checks, type/build gates and generated API contract gate |
| Cross-stack workflow | Full backend/frontend gates plus migrated seeded browser path for affected critical workflow |
| Model or migration | Fresh and representative upgrade migration tests, constraints, reconciliation, cleanup and owner-plan rollback or backup/restore evidence; Plan 12 evidence is required for profile/freeze claims |
| Auth, authorisation, audit, protected data or centre scope | Negative decision matrix, real-cookie integration, targeted mutation where declared, owner-plan browser denial path, Security review and independent QA |
| Release candidate | Full regression, declared mutation targets, browser matrix, runtime/profile evidence, fixture verification, installer/upgrade/rollback gates from Plan 14 and accepted residual risks |

Pull requests run each core job only when its input paths change (Decision Log
2026-10-21); pushes and manual runs run every job. Specialised jobs are additive. Push-to-main
CI detects drift or governance bypass but is not a substitute for pre-merge gates.
Until provider branch protection is available, the recorded governance exception
requires a short-lived branch, pull request, green applicable checks and review
before merge. Direct-main emergency changes need recorded approval, the same suite
immediately after the change and a follow-up review.

## Ordered Packages

Every package must name exact changed files before activation, exact no-touch paths,
first failing command, verification command, evidence path and package recovery. The
allowed paths below are maximum boundaries for approval; package pull requests must
shrink them to the concrete files touched.

### Package 1: Baseline, Registry and Approved Policy

Contract: documentation, inventory and read-only measurement only. Allowed paths:
`docs/`, `evidence/testing/` and bounded read-only inventory/report scripts under
`scripts/`. No-touch: application runtime, tests, lockfiles, Dockerfiles, workflows,
fixture data and generated contracts. No production code, test rewriting, workflow
enforcement or threshold claim. First red: inventory reports unclassified tests,
unmapped routes, missing contract/browser gates and absent coverage/mutation reports.
Verify: run documentation validation and read-only inventory on a clean checkout.
Evidence: `evidence/testing/plan-18-baseline-<sha>/`. Recovery: delete generated
reports and restore docs-only diff. Handoff: approved taxonomy, owner matrix, risk
classes, coverage-floor methodology, test-runtime budgets and route/workflow
coverage registry tied to an immutable SHA and recorded CI runner image identity.

- Inventory backend routes/services/migrations/adapters and frontend routes/API
  clients/components against existing tests and owning plans.
- Record test counts by layer, duration, skips, warnings and failure mode. Separate
  current capability from planned claims in completed and active plans.
- Define critical workflows: login/logout/session, centre isolation, user/role
  administration, member/family, sevadar/assignment, waitlist, rotation, protected
  files/exports, migration/restore and release startup.
- Approve coverage-floor methodology, exclusions policy and floor-change ownership.
  Numeric reports and floors are Package 5 deliverables after classified tests and
  approved coverage tools exist. Approve PR, scheduled and release time budgets;
  target core PR feedback within 15 minutes on a recorded hosted-runner image
  identity, without skipping required checks to meet the budget.

### Package 2: Backend Isolation, Taxonomy and Regression Foundation

Contract: depends Package 1. Allowed paths: `apps/backend/pyproject.toml`,
`apps/backend/uv.lock`, `apps/backend/app/tests/`, backend test helpers and the
backend test job in `.github/workflows/app-ci.yml` if needed. No-touch: backend
domain models/routes/services except test-only imports, frontend files, fixture data,
release workflows and Docker build instructions unless dependency installation
changes force the documented sync set. No domain schema or behaviour change. First
red: a test proves current in-memory `create_all` cannot satisfy the integration
marker; guard tests prove dev-path, pre-import config, missing Alembic migration,
foreign-key-off and leaked-file failures. Verify: strict marker collection, unit
suite, migrated integration suite and cleanup probe. Evidence:
`evidence/testing/plan-18-backend-isolation-<sha>/`. Recovery: revert test config
and lock changes together, delete temp DBs/sidecars and rerun the prior backend CI
suite. Handoff: strict markers and separate fast unit versus migrated integration
commands.

- Keep in-memory `create_all` only in explicitly marked narrow unit fixtures.
- Add a unique temporary file-backed SQLite fixture that runs Alembic, enables
  constraints, seeds through approved helpers and removes all database sidecars.
- Separate real-cookie clients from authorisation-override clients by fixture and
  marker. Add collection checks that prevent override fixtures in integration/e2e.
- Add migration, transaction rollback, invalid-input, permission and representative
  route registry tests. Feature plans fill domain-specific matrix rows.
- Enable strict pytest configuration, warning review, skip/xfail expiry metadata and
  machine-readable test results. Fix known warnings rather than suppressing them.

### Package 3: OpenAPI and Frontend Test Foundation

Contract: depends Packages 1-2. Allowed paths: deterministic OpenAPI export/verify
scripts, `packages/api-contracts/`, `apps/frontend/package.json`,
`apps/frontend/package-lock.json`, frontend generated types, frontend test config,
test support, focused tests and frontend/contract CI jobs. No-touch: backend API
semantics, backend domain code, fixture data, signing/publication workflows and
release jobs. No handwritten competing schema. First red: generated contract differs
from backend OpenAPI; current manually mirrored types drift; representative component
lacks interaction/accessibility coverage. Verify: contract drift, frontend unit/
component/a11y commands, frontend build and clean worktree. Evidence:
`evidence/testing/plan-18-contract-frontend-<sha>/`. Recovery: revert generator,
generated types, frontend dependency and workflow changes together. Handoff: one
deterministic contract command and separate frontend unit/component commands.

- Export and validate OpenAPI from the approved app factory under test settings.
- Select and pin one deterministic TypeScript generator under Decision 023. Generate
  into one owned path and fail when regeneration dirties the worktree.
- Define compatibility checks for removed/renamed endpoints, request fields,
  response fields and enums. Intentional breaks need accepted API migration notes.
- Add Vitest DOM, Testing Library, user-event and API-boundary mocking or approved
  equivalents after dependency review. Do not mock business behaviour inside the
  component under test.
- Cover API client error mapping, loading/empty/error states, forms, permission-
  sensitive controls and accessibility semantics for each changed critical screen.

### Package 4: Browser, Runtime and Visual Regression Harness

Contract: depends Packages 2-3, the Plan 16 generic browser-runner handoff and Plan
17 Package 2/3 reviewed seed command/manifest. The prerequisite handoffs are now
recorded. Allowed paths: `apps/frontend/package.json`,
`apps/frontend/package-lock.json`, browser runner/config/tests, Compose test profile,
deterministic seed orchestration, test-only certificates and browser evidence upload.
No-touch: feature behaviour, auth policy, fixture source files unless Plan 17 hands
them off, release signing/publication workflows and installer jobs. No production
bypass, copied database, live external integration or feature redesign. First red:
browser harness cannot boot the migrated/seeded Compose runtime, load the UI shell,
probe backend health and clean up processes/volumes. Domain/login/denial scenarios
come from owner plans such as Plan 16 and Plan 17. Verify: reproducible local and CI
browser harness command plus teardown probe. Evidence:
`evidence/testing/plan-18-browser-runtime-<sha>/`. Recovery: stop Compose, remove
volumes/temp files, revert runner dependencies/config and rerun frontend/build gates.
Handoff: generic browser runner and evidence format.

- Select and pin Playwright or an approved equivalent, including browser binaries
  and cache policy. Run frontend, backend and database through declared Compose
  profiles, not developer-host services.
- Implement generic harness probes for runtime boot, UI shell load, backend health,
  frontend/backend connectivity and cleanup. Owning plans add login, logout,
  centre-scoped workflow and cross-centre denial scenarios.
- Add keyboard, focus, accessible-name and critical automated accessibility checks.
  Test desktop and mobile viewports for changed user-facing workflows.
- Use reviewed screenshots only for stable high-value visual contracts. Mask dynamic
  values, record browser/viewport/font identity and require human review for baseline
  changes.
- Capture trace, screenshot, console/network failure and server logs on failure;
  redact credentials, cookies and protected data before upload.

### Package 5: Coverage Ratchet and Mutation Gate

Contract: depends stable Packages 2-4 tests. Allowed paths: pinned coverage/mutation
dependencies in `apps/backend/pyproject.toml`, `apps/backend/uv.lock`,
`apps/frontend/package.json`, `apps/frontend/package-lock.json`, runner
configuration, reporting scripts and quality CI jobs. No-touch: production runtime
code, domain behaviour, release signing/publication and fixture generation. No
production change made only to satisfy instrumentation. First red: coverage checker
accepts a floor decrease; mutation pilot leaves a high-risk decision mutation alive.
Verify: baseline/floor comparison, changed-code policy and targeted mutation report.
Evidence: `evidence/testing/plan-18-coverage-mutation-<sha>/`. Recovery: revert tool,
lock, config and workflow changes together; delete generated reports/workspaces.
Handoff: reviewed baselines, target manifests and deterministic reports.

- Add backend line/branch and frontend line/branch/function/statement reports using
  pinned tools compatible with the locked runtimes.
- Compare candidate reports with version-controlled floors and changed-code policy.
  Floor changes appear as explicit reviewed diffs, never hidden CI variables.
- Pilot backend mutation selection against declared critical modules. Bound each
  mutant process, total run time and generated workspace size.
- Add surviving-mutant review format containing module/line, operator, classification,
  test gap or equivalence proof, owner, due date and reviewer.
- Run frontend mutation baseline only after Package 3 acceptance. Keep it scheduled
  until runtime and signal support a bounded pull-request gate.

### Package 6: CI Enforcement, Reporting and Release Handoff

Contract: depends Packages 1-5. Allowed paths: `.github/workflows/app-ci.yml`, new
quality-only workflow files if approved, quality scripts, documentation/evidence and
release-gate interfaces. No-touch: Plan 05 fixture publication semantics, Plan 14
release/signing/publication workflows, secrets, trusted publishers and installer
jobs unless their owners provide explicit handoff. No weakening of existing gates,
secret-bearing PR jobs or publication from untrusted code. First red: deliberate
unit, integration, contract, skip, cleanup, coverage-floor, mutation and browser
failures each leave CI green or omit evidence. Verify: intentional failure probes,
required-check manifest and artefact review. Evidence:
`evidence/testing/plan-18-ci-release-gates-<sha>/`. Recovery: restore prior workflow
from reviewed diff and rerun last accepted CI suite. Handoff: required-check manifest
and independent QA report on the final immutable candidate.

- Split fast unit/component feedback from integration, contract, browser and mutation
  jobs while preserving a single required aggregate disposition.
- Upload bounded JUnit, coverage, contract, mutation and browser artefacts with
  commit SHA, tool versions, command, trust class and retention. Never upload test
  databases containing anything beyond reviewed synthetic fixtures.
- Add scheduled full critical mutation, browser/runtime and dependency-regression
  runs. A scheduled failure creates owned triage and blocks release until resolved;
  it does not silently make an unrelated historical pull request fail.
- Add release-candidate workflow inputs that verify exact candidate SHA/digests and
  consume Plan 12, Plan 14 and Plan 17 evidence without rebuilding authority from a
  different revision.
- Configure provider-required checks when available. Until then, retain governance
  evidence showing PR, review and green checks before merge.
- Run independent QA against an immutable candidate. If findings require changes,
  create a new candidate SHA/digest, rerun affected checks and then rerun the full
  required suite before final QA `PASS`.

## Concrete Steps

1. Create an immutable baseline inventory and reconcile current implementation
   against testing claims in Specs 00-21 and Plans 00-17.
2. Approve taxonomy, ownership, critical workflow registry, coverage-floor method,
   mutation targets, exceptions and runtime budgets.
3. Add strict backend markers and migration-driven disposable SQLite integration
   fixtures; prove every isolation guard with a failing test first.
4. Add deterministic OpenAPI generation/drift checks and replace manual frontend
   contract mirroring through one reviewed generated authority.
5. Add frontend component/accessibility foundation and migrated/seeded browser
   harness; prove no authentication or centre-scope bypass.
6. Capture coverage baselines, approve version-controlled floors and enforce a
   non-decreasing ratchet plus changed-code policy.
7. Pilot targeted backend mutation testing, disposition every survivor and expand
   only to stable critical modules; baseline frontend mutation later.
8. Wire pull-request, scheduled and release jobs with bounded evidence artefacts,
   governance/provider enforcement and independent QA reruns.

Each package uses a separate short-lived feature branch and pull request. A package
does not start until its prerequisite evidence is accepted. Tool/dependency changes
must update manifests, locks, Docker install contract and CI together where affected.

## Validation

Commands below are target interfaces to be made executable by their owning package.
Package 1 must replace any incompatible command before approval and record why.

- Backend static and full suite, from `apps/backend`:
  `uv sync --locked`, `uv run --locked ruff check .`,
  `uv run --locked ruff format --check .`, `uv run --locked mypy app`,
  `uv run --locked --env-file .env.test pytest --strict-config --strict-markers`.
- Backend layers, from `apps/backend`:
  `uv run --locked --env-file .env.test pytest -m unit`, then
  `uv run --locked --env-file .env.test pytest -m integration`; expected no
  cross-layer fixture use, warnings, unexpected skips or leaked DB/WAL/SHM files.
- Backend coverage, from `apps/backend`:
  `uv run --locked --env-file .env.test pytest --cov=app --cov-branch
  --cov-report=term-missing --cov-report=xml:coverage.xml`; expected configured
  global/package floors and changed-code ratchet pass.
- Migration/runtime, from repository root:
  `uv run --locked python scripts/run_migration_runtime_tests.py --profile sqlite
  --fresh --upgrade --rollback-or-restore --backup-restore --crash-recovery
  --busy-timeout --workdir <tmp>`; expected unique disposable DB paths, Alembic from
  empty state, foreign keys enabled, rollback or restore proof, no retained DB/WAL/
  SHM files and no retained processes. MySQL is blocked until Plan 12 records the
  exact target server image digest and config; then run the same script with
  `--profile mysql --compose-file docker-compose.yml --compose-file docker-compose.mysql.yml
  --database-image <plan-12-approved-mysql-image@sha256:...>` and fail if Compose
  resolves any floating image tag.
- Contract, from repository root:
  `python scripts/verify_api_contract.py`; expected valid deterministic OpenAPI,
  generated frontend types unchanged and no unapproved compatibility break.
- Dependency scans, from repository root:
  `python scripts/run_dependency_scans.py --frontend apps/frontend --backend apps/backend
  --scriptless-npm-install --npm-audit --pip-audit --osv --trivy-source --trivy-image
  <image@sha256:...> --exception-register <approved-exceptions.json> --report-dir <tmp>/dependency-scans`;
  expected pinned scanner versions, raw JSON and exit status preserved, no lifecycle-
  script execution during audit install and no unapproved/expired finding.
- Frontend build/test, from a clean secretless job after dependency scans:
  `npm ci`, `npm run format`, `npm run lint`, `npm run typecheck`,
  `npm run test:unit`, `npm run test:component`, `npm run test:coverage`,
  `npm run build`; expected approved floors and zero warnings/unexpected skips.
- Generic browser harness, from `apps/frontend`: `npm run test:e2e:harness`;
  expected migrated/seeded Compose boot, UI shell load, backend health, frontend/
  backend connectivity, desktop/mobile project startup and cleanup, with no console,
  network, accessibility or cleanup failure.
- Owner-plan browser scenarios, from `apps/frontend`: `npm run test:e2e`; expected
  real-cookie critical paths only after Plan 16/domain plans supply scenario ownership
  and fixtures. These scenarios are release gates, not Package 4 completion gates.
- Mutation, from each target workspace: use the Package 5 pinned wrapper and target
  manifest; expected no high-risk survivor, no tool error/timeout and no decrease
  from the stored target floor. Exact engine command is a Package 5 activation
  blocker, not a blocker for approving this strategy.
- Repository: `python scripts/validate_docs.py docs`, then after Package 6
  `python scripts/validate_docs.py docs --strict-plan-conformance`,
  `docker compose config --quiet`, `docker compose build`; expected zero documentation
  issues, enforced plan headings/statuses/authority/evidence fields and reproducible images.
- CI failure probes: intentional unit, integration, contract drift, unexpected skip,
  coverage reduction, surviving mutant, browser denial and cleanup leak each fail the
  named job and aggregate gate.
- Performance: core pull-request feedback target is at most 15 minutes elapsed on a
  recorded hosted-runner image identity; scheduled mutation target is at most
  60 minutes. Exceeding a budget triggers profiling, safe caching or sharding, never
  silent test removal.
- Independent QA: separate reviewer records findings against one immutable SHA. Any
  correction creates a new immutable candidate SHA/digest; targeted and full suites
  rerun there, and `PASS` may be issued only for the final corrected target.

## Exit Criteria

- Test layers, markers, ownership and commands are documented and executable from a
  clean checkout.
- Unit tests remain fast and isolated; integration tests use migrated disposable
  databases; browser tests use migrated reviewed fixtures and real authentication.
- Every API change has deterministic OpenAPI/client drift evidence.
- Backend and frontend coverage reports have approved version-controlled floors that
  cannot be lowered without explicit expiring approval.
- Declared critical mutation targets have current reports, no unresolved high-risk
  survivors and non-decreasing target floors.
- Critical workflows have positive, invalid-input, permission, centre-isolation and
  failure-path coverage at the appropriate layers.
- Every fixed defect receives a permanent regression test or a named approved reason
  why executable regression is impossible.
- Pull-request CI reports warnings, skips, test results, contracts, coverage,
  mutations and browser failures without retry masking.
- Release candidate receives full regression, runtime, browser, mutation and
  independent QA evidence tied to exact candidate identity.
- Provider-enforced required checks are configured when available; until then, every
  merge retains governance evidence matching the approved exception.

## Recovery

Introduce gates package by package. If a runner or report is nondeterministic, stop
at that package, preserve failing evidence and restore the previous reviewed workflow
while tests remain runnable locally. Do not delete tests, lower floors, add retries,
broaden exclusions or relabel failures to recover a merge.

Coverage and mutation floors are version-controlled. Revert a faulty tool/config
change with its lock and workflow changes, then rerun the last accepted suite. Remove
temporary databases, browser processes, containers and generated workspaces after
failure; preserve only bounded redacted reports. A suspected production-data or
secret leak stops artefact publication and follows Security/Privacy incident handling.

## Artefacts and Interfaces

Test taxonomy and owner matrix; route/workflow coverage registry; strict runner
configuration; migrated SQLite fixtures; OpenAPI and generated TypeScript contract;
unit/component/integration/browser suites; coverage XML/LCOV/HTML; mutation target
manifest and survivor register; JUnit and browser traces; CI required-check manifest;
exception register; independent QA report; release handoffs to Plans 12, 14, 16 and 17.

## Final Evidence

Immutable target SHA and image digests; exact tool versions and commands; baseline
and final test counts/durations; warnings/skips/xfails; database cleanup proof;
OpenAPI/client diff; coverage floors and reports; mutation scores and survivor
dispositions; browser/runtime traces; intentional gate-failure results; provider or
governance merge evidence; QA findings/reruns; skipped checks, exceptions, residual
risks and accepted handoffs.
