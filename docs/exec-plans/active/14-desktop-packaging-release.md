# Desktop Packaging and Release

Status: Active
Owner: Lead developer
Approvers: Product, Platform, Security, QA
Date: 2026-07-27
Authority/spec: [Spec 19](../../product-specs/19-desktop-packaging-release.md),
[Decision 008](../../decisions/008-desktop-packaging-release-trains.md),
[Decision 009](../../decisions/009-repository-topology.md),
[Decision 023](../../decisions/023-stable-dependency-baseline-and-upgrade-governance.md)
Scope label: reliability
Approval evidence:
Feature branch: `feat/pyinstaller-packaging-paths`

## Purpose

Build, attest, test, promote signed Windows/macOS releases from one immutable monorepo commit. Matching QA fixture. Existing-install upgrade, migration and rollback are tested.

## Progress

- [ ] Decisions/spec approved, incl Decision 009 ratification; Plans 00/05/11 handoffs accepted.
- [ ] Dev build + publication red baselines captured.
- [ ] Signed RC install/upgrade/rollback evidence complete.
- [ ] Stable promotion equality + rollout controls proved.
- [ ] Independent QA/rerun + release handoff complete.

Implementation baseline now present:

- Stable Windows/macOS data roots outside replaceable package.
- Backup-gated local migration runner with SQLite backup API.
- Native-target PyInstaller backend, Next standalone frontend and pinned Node runtime.
- Deterministic archive, SBOM, checksum and provenance manifest generation.
- Release manifest verification and byte-preserving RC promotion checks.
- Unsigned internal development workflow and signed RC workflow hooks.
- Package root carries `kiosk/` (copy of `apps/kiosk`) and `Readme.txt` (copy of
  `packaging/desktop/Readme.txt`) beside `backend/` and `frontend/`; build layout
  check and release manifest verification require both.

## Discoveries

Record only facts changing target matrix, signing, provenance, rollout or recovery.

## Decision Log

| Date       | Decision                                                               | Reason                                                                                   | Consequence                                                                                                                                                                                           |
| ---------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-07-27 | Release work removed from Plan 05.                                     | Fixture generation and release promotion have different authority/risk.                  | Plan 05 supplies verified fixture input only.                                                                                                                                                         |
| 2026-07-29 | Windows/macOS packages must support existing local data upgrades.      | Centres may run SIMS from local laptops without Docker or hosted SSO.                    | Installer design keeps SQLite/media data outside replaceable app package and ships upgrade instructions.                                                                                              |
| 2026-07-29 | Restricted unsigned packages are allowed for initial cross-OS testing. | Signing accounts and identities may not be ready before package install/upgrade testing. | Label `UNSIGNED-TEST`, restrict to nominated internal testers, retain immutable metadata, expire the exception at signed RC approval and never use unsigned packages for external/production release. |
| 2026-10-21 | Development artefacts keep one day; RC artefacts keep only the latest RC. | Actions storage exhausted the monthly allowance and blocked every CI job. | [Decision 037](../../decisions/037-actions-artefact-retention.md). Stable promotion must use the latest RC run ID. |
| 2026-10-25 | Card QR origin is a per-deployment runtime setting, not a build constant. Approved by the repository owner. | Each state needs its own `PUBLIC_APP_ORIGIN` from one shared package; the launcher forced `localhost`. | An optional `sims-config.env` beside `sims-backend.exe` is copied into the data directory on every start; the frozen backend reads data-directory `sims-config.env` then `.env` (`.env` wins); launchers stop setting `PUBLIC_APP_ORIGIN`. No file keeps the `http://localhost:3000` default. The frontend build-time origin is unchanged: phone and kiosk scans open the card URL, so `/check-in` receives a bare token and never applies the host check. |
| 2026-11-01 | The desktop package may serve network users; backend and frontend listen on `0.0.0.0`, unencrypted unless a local HTTPS reverse proxy is added. Approved by the repository owner. | States run the Windows package on servers without Docker; the browser API address and allowed origin were fixed to localhost. | [Decision 039](../../decisions/039-desktop-package-lan-server.md). The frontend calls `/api` on its own origin and Next forwards it to `127.0.0.1:8000`; the sign-in guard no longer intercepts `/api`; `ALLOWED_ORIGINS` comes from `sims-config.env`; session cookies are `Secure` when every allowed origin is HTTPS. |
| 2026-11-01 | Every package ships `backend/sims-config.env` with each setting commented out and explained; start copies it only when a setting is active. Approved by the repository owner. | Operators recreated the file for every CI package. | An untouched template never replaces the data-folder copy, so upgrades keep the configured origins. |

## Review Note: Selective Development Builds

User review on 2026-07-30 asked whether Windows/macOS package generation can be
on demand or otherwise selective to reduce cost during initial package testing.
This note is not an amendment to accepted Decision 008 until Product, Platform,
Security and QA approve it.

Research result: keep signed RC/stable release controls unchanged, but replace
unconditional Windows/macOS development installers with four levels:

1. every merge runs ordinary CI and a cheap packaging preflight/manifest check
   where practical;
2. packaging-sensitive path changes automatically build selected unsigned
   development artefacts;
3. `workflow_dispatch` with typed inputs builds Windows, macOS or both on
   demand for nominated internal testers;
4. protected tags still drive signed RC/stable release workflows and byte-
   identical stable promotion.

Commit-message switches such as `[package]` are not recommended as the primary
control because typos, rebases and audit review are weak. If retained later,
they should be a convenience only.

Proposed Decision 008 amendment for review:

> Every successful `main` merge runs ordinary CI and a lightweight packaging
> preflight. Windows/macOS development installers are built automatically only
> when reviewed packaging-sensitive paths change, or when an approved
> `workflow_dispatch` request selects targets. Tagged RC/stable release builds
> remain protected, signed and governed by the existing immutable promotion
> contract. Selected development artefacts retain source/digest/provenance
> metadata and bounded retention.

Electron/Tauri research outcome: neither shell replaces the Python backend,
migrations, local data directory or backup contract. Start with the packaged
Python backend plus frontend bundle. Run a short Tauri spike only if native
windowing, single-instance control, updater or OS integration becomes a release
requirement. Do not add Electron merely for familiarity; it has a larger bundled
runtime and stricter hardening burden.

## Review Note: Lean Runtime and Package Budget

User review on 2026-07-30 asked for a lean package/runtime performance plan
before changing the desktop bundle. This note is a draft only; Product,
Platform, Security and QA must approve any runtime target change.

Current facts:

- `apps/frontend/next.config.ts` uses `output: "standalone"`, so the frontend
  package still expects a Node runtime.
- Static export may remove the Node server, but it is not a safe mechanical
  switch. The frontend has dynamic UUID routes and API-backed authenticated
  screens, so a route and Next-docs review is required before changing
  `next.config.ts`.
- No package-size, cold-start, memory, password-hash timing or local-SQLite
  throughput baseline is accepted yet. Optimisation starts after measurement on
  the declared target matrix, including the slowest supported local hardware.

Draft approach for review:

1. Keep the default target as packaged Python backend plus Next standalone
   frontend until evidence proves a leaner runtime meets feature parity.
2. Add release-budget baselines before packaging implementation: installer size,
   unpacked size, first launch, warm launch, idle memory, password hash/create/
   verify timing, peak memory during import/report flows, and representative
   SQLite p95 query timings on the QA fixture.
3. Apply low-risk reductions first: production-only dependencies, Next
   standalone tracing, excluded tests/docs/dev artefacts, compressed static
   assets, and external local data directory kept outside the replaceable app
   package.
4. Evaluate static export only as a separate spike after reading the relevant
   Next guides in `node_modules/next/dist/docs/` and proving every dynamic route,
   auth gate, API call and fallback path still works in the desktop runtime.
5. Reject any option that removes migration, backup/restore, audit, media or
   offline local-data guarantees. Smaller package is not acceptable if recovery
   or centre operations degrade.

Proposed budget gates for Package 1 review:

- Installer and unpacked sizes recorded per target OS, with deltas explained.
- First-launch and warm-launch timings captured on the lower-bound supported
  hardware for each Windows/macOS OS/architecture target.
- Password hash/create/verify timings captured on the lower-bound supported
  hardware for each Windows/macOS OS/architecture target. Development-laptop
  timing is not release evidence.
- Local SQLite dashboard, attendance and member-search queries meet agreed p95
  targets on the QA fixture or record blocking fixes in the owning plan.
- Static-export decision recorded as keep, spike or reject with route evidence.

## Non-goals

- Fixture content/generation, dependency selection, repo cutover.
- Feature/schema changes.
- Rebuilding stable assets after RC approval.
- Rolling aliases or mutable release tags/assets.

## Context and Contracts

- Plan 11 supplies authoritative monorepo SHA; Plan 00 supplies locked build matrix.
- Plan 05 supplies fixture archive, inner manifest and signed publication envelope;
  Plan 17 must add operational demo rows before release-candidate QA. This plan
  publishes trusted-main/RC copies only.
- Untrusted PR code never runs with publication, signing, cache-write or release secrets.
- Privileged publisher uses fresh runner, reviewed base workflow, inert exact-
  digest inputs; no PR checkout/hooks or shared writable cache/workspace.
- Every external action/reusable workflow pinned to reviewed full commit SHA.
- RC and stable assets refer to same tested source SHA and byte-identical digests.
- Local data directory is stable across upgrades and outside the replaceable app
  package. SQLite database, WAL/SHM state and media folder are handled by backup/
  restore and migration tools, not live file copy.
- Operator upgrade guide is a release asset: stop SIMS, create verified backup,
  install package, run local migration runner, verify media manifest, smoke-test
  launch, then apply rollback guidance if needed.
- Release input needs signed publication envelope trust class `TRUSTED-MAIN` or
  `TRUSTED-RC`, event/ref bound to protected `main` or immutable RC tag. Reject
  `UNTRUSTED-UNMERGED` regardless of matching SHA/digest.
- Owned tracked paths: `.github/workflows/desktop-development.yml`,
  `.github/workflows/desktop-release.yml`, `packaging/`, `scripts/build_desktop.py`,
  `scripts/verify_release_manifest.py`, `scripts/promote_release.py`, release tests/
  runbook. No-touch: quality workflows (Plan 00), `qa-fixture.yml` (Plan 05), repo-
  cutover scripts/settings (Plan 11), app/domain/schema code.

## Ordered Packages

### Package 1: Development Build

Prerequisite: Plans 00/11. Allowed: root workflows, packaging config, version metadata, tests. No app behaviour. Red: unpinned action, stale SHA, shared untrusted cache, unsigned metadata, unsupported target. Package 1 may produce an `UNSIGNED-TEST` installer under the Decision 008 exception; Package 2/3 installers must be signed. Current Decision 008 still requires immutable per-merge artefacts with attestations; [Decision 037](../../decisions/037-actions-artefact-retention.md) sets one-day retention; the selective-build review note above must be approved before changing workflow triggers.
API `created_at`/`expires_at` interval must equal one day within platform timestamp precision; shorter or longer artefact removed, publication fails.

### Package 2: Release Candidate

Prerequisite: Package 1, Plan 05 fixture handoff, Plan 17 operational fixture
handoff and Plan 12 production-freeze recommendation. Build signed Windows/macOS RC
from immutable prerelease QA tag while embedding final target SemVer. Attach installer,
SBOM, checksums, provenance, support notes, matching trusted-main/RC fixture. Red:
install/upgrade from an existing SQLite/media data directory, migration, backup,
rollback, trust-class, signature or fixture-envelope mismatch. Handoff: immutable
signed RC manifest + QA target.

### Package 3: Stable Promotion and Rollout

Prerequisite: Package 2 PASS bound to signed RC manifest: source SHA plus installer,
fixture, SBOM, checksum, provenance digests. Promote existing RC bytes; no rebuild.
Verify embedded final SemVer, every digest, signatures, attestation producer.
Pilot, health check, staged rollout, rollback, incident comms. Red: moved tag,
changed byte/version or failed health threshold.

## Concrete Steps

1. Approve target OS/architecture, minimum supported hardware, signing
   identities, support window and stable data-directory locations. Create feature
   branch, capture red workflow/provenance/cache/permission/version tests, set
   plan `Active` before implementation.
2. Build dev artefacts from protected `main`; verify attestations and expiry.
3. Tag immutable RC; sign and test clean install, upgrade, migration, rollback.
4. Run formal QA against RC installer and exact matching fixture.
5. Product, Platform, Security, QA record go/no-go approval bound to signed RC
   manifest. Promote byte-identical assets only after unanimous go.
6. Pilot, observe bounded health window, roll out or restore prior signed release.

## Validation

- Root: exact Plan 00 lock/lint/type/test/build/scan/Compose commands pass.
- Build: `uv run python scripts/build_desktop.py --source-sha <sha> --version
  <final-semver> --target windows-x86_64 --output dist/windows` and equivalent
  `macos-arm64`/`macos-x86_64`; Package 1 may expect an `UNSIGNED-TEST`
  installer, while Package 2/3 expect signed installers, SBOM, checksums and
  provenance subjects in `dist/release-manifest.json`.
- Verify: `uv run python scripts/verify_release_manifest.py
  dist/release-manifest.json`; `signtool verify /pa /all <embedded-executable>` on
  Windows; `codesign --verify --deep --strict <embedded-executable>` and
  `xcrun notarytool history` on macOS.
- Workflow: permission/action-pin/cache isolation tests fail unsafe fixtures, pass reviewed workflow; no PR execution/shared writable cache, and attestation subject SHA/digests and allowlisted repository/workflow producer identity match.
- Windows/macOS: clean install, upgrade from supported prior version with existing
  SQLite database and media folder, backup, migration, launch/smoke, auth
  password-hash timing, uninstall and rollback on declared target matrix. Include
  the lower-bound supported hardware for each Windows/macOS OS/architecture
  target. Test proves no live database file copy and no app-package data loss.
- Promotion: `uv run python scripts/promote_release.py --rc-manifest <signed-json>
  --stable-version <semver> --approval <signed-go-no-go>
  --approval-signature <signature> --approval-public-key <public-key>`; source SHA,
  embedded version and all digests match, zero byte/version change.
- Independent QA report binds immutable RC SHA/tag, signed manifest, installer/
  fixture/SBOM/checksum/provenance digests. Every correction creates new RC and
  reruns full required suite on those exact bytes before PASS.

## Recovery

Stop publication on mismatch. Freeze release environment; revoke affected token/
signer, withdraw compromised tag/assets without overwrite. Select prior release only
from offline rollback allowlist (digest, signer, signing time outside compromise
window), run installer rollback and health suite: 100% launch/migration smoke, zero
P0/P1, zero data-hash mismatch during 24-hour pilot. If none safe, issue newly signed
recovery release. Restore data only from verified pre-upgrade backup when forward
compatibility fails: freeze writes before restore, or capture/verify/replay every
post-backup delta under audited reconciliation. Never discard writable-pilot changes
or edit/re-sign failed assets in place.

## Artefacts and Interfaces

Target matrix, workflow/action manifest, installers, fixture, SBOM, checksums, signatures, attestations, upgrade guide, QA report, rollout telemetry, support and rollback record.

## Final Evidence

Source/tag/asset SHAs and digests, producer/signing identity, exact commands/results, install/upgrade/rollback and QA evidence, rollout disposition, skipped checks, residual risk, support handoff.
