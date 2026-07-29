# Desktop Packaging and Release

Status: Draft
Owner: Lead developer
Approvers: Product, Platform, Security, QA
Date: 2026-07-27
Authority/spec: [Spec 19](../../product-specs/19-desktop-packaging-release.md),
[Decision 008](../../decisions/008-desktop-packaging-release-trains.md),
[Decision 009](../../decisions/009-repository-topology.md),
[Decision 023](../../decisions/023-stable-dependency-baseline-and-upgrade-governance.md)
Scope label: reliability
Approval evidence:
Feature branch:

## Purpose

Build, attest, test, promote signed Windows/macOS releases from one immutable monorepo commit. Matching QA fixture. Existing-install upgrade, migration and rollback are tested.

## Progress

- [ ] Decisions/spec approved, incl Decision 009 ratification; Plans 00/05/11 handoffs accepted.
- [ ] Dev build + publication red baselines captured.
- [ ] Signed RC install/upgrade/rollback evidence complete.
- [ ] Stable promotion equality + rollout controls proved.
- [ ] Independent QA/rerun + release handoff complete.

## Discoveries

Record only facts changing target matrix, signing, provenance, rollout or recovery.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Release work removed from Plan 05. | Fixture generation and release promotion have different authority/risk. | Plan 05 supplies verified fixture input only. |
| 2026-07-29 | Windows/macOS packages must support existing local data upgrades. | Centres may run SIMS from local laptops without Docker or hosted SSO. | Installer design keeps SQLite/media data outside replaceable app package and ships upgrade instructions. |
| 2026-07-29 | Restricted unsigned packages are allowed for initial cross-OS testing. | Signing accounts and identities may not be ready before package install/upgrade testing. | Label `UNSIGNED-TEST`, restrict to nominated internal testers, retain immutable metadata, expire the exception at signed RC approval and never use unsigned packages for external/production release. |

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

Prerequisite: Plans 00/11. Allowed: root workflows, packaging config, version metadata, tests. No app behaviour. Red: unpinned action, stale SHA, shared untrusted cache, unsigned metadata, unsupported target. Package 1 may produce an `UNSIGNED-TEST` installer under the Decision 008 exception; Package 2/3 installers must be signed. Build immutable per-merge artefacts with attestations and seven-day retention.
API `created_at`/`expires_at` interval must equal seven days within platform timestamp precision; shorter or longer artefact removed, publication fails.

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

1. Approve target OS/architecture, signing identities, support window and stable
   data-directory locations. Create feature branch, capture red workflow/provenance/
   cache/permission/version tests, set plan `Active` before implementation.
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
  dist/release-manifest.json`; `signtool verify /pa <installer>` on Windows;
  `codesign --verify --deep --strict <app>` and `spctl --assess <app>` on macOS.
- Workflow: permission/action-pin/cache isolation tests fail unsafe fixtures, pass reviewed workflow; no PR execution/shared writable cache, and attestation subject SHA/digests and allowlisted repository/workflow producer identity match.
- Windows/macOS: clean install, upgrade from supported prior version with existing
  SQLite database and media folder, backup, migration, launch/smoke, uninstall,
  rollback on declared target matrix. Test proves no live database file copy and no
  app-package data loss.
- Promotion: `uv run python scripts/promote_release.py --rc-manifest <signed-json>
  --stable-version <semver> --approval <signed-go-no-go>`; source SHA, embedded
  version and all digests match, zero byte/version change.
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
