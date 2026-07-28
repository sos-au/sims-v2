# Monorepo Cutover

Status: Completed
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA, Product
Date: 2026-07-27
Authority/spec: [Decision 009](../../decisions/009-repository-topology.md),
[Spec 20](../../product-specs/20-repository-topology.md)
Scope label: migration
Approval evidence: User explicitly approved implementation on 2026-07-28.
Feature branch: main, direct promotion already completed at recorded candidate SHA.
Post-cutover normal development uses governed short-lived feature branches.

## Purpose

Promote approved subtree candidate atomically. Monorepo become authoritative. Archive source repos. No dual-write window. No private-content exposure.

## Progress

- [x] Decision 009 ratified, Plan 06 signed handoff + spec 20 approval verified.
- [x] Final source freeze, candidate + recovery baselines captured.
- [x] Atomic promotion + authority switch done at candidate base `c3b63fc`.
- [x] Source repos archived/read-only, post-cutover gates pass.
- [x] Independent QA, abort/restore rerun, handoff done.

## Discoveries

Record only facts changing promotion, recovery, source-lock or exposure risk.

- GitHub account has push access but no admin access on source repositories; archive
  requests return HTTP 404 and require owner/admin action.
- Source repositories are now archived. Target `main` branch protection is not
  available on the current private GitHub plan, so user approved governance control:
  feature branches, pull requests, applicable CI/QA evidence before merge and
  feature-branch cleanup after merge. Direct `main` pushes are only for approved
  migration or emergency changes with recorded evidence.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Keep cutover separate from Plan 06. | Preflight must not self-authorise repository-boundary change. | Promotion needs explicit approval + feature branch. |
| 2026-07-28 | Use governance control while provider branch protection is unavailable. | Current private GitHub plan reports `main` as unprotected and does not provide enforcement. | Direct `main` pushes prohibited by process except approved migration/emergency; CI/QA evidence required before merge. |

## Non-goals

- History filtering, path-map design, subtree experiments — Plan 06 owns them.
- App, schema, dependency, feature changes.
- Reading, moving, staging or publishing private analysis workspace.
- Ongoing subtree sync or writes to both topologies.

## Context and Contracts

- Consume Plan 06 signed source/ref/path/LFS/filter/scan/restore manifests unchanged.
- Source repos stay write-locked from final SHA check through archive confirmation.
- Candidate target SHA must equal signed handoff candidate. Rebuild needs Plan 06 rerun.
- Promotion updates target remote/default branch, branch-control and CI authority as one bounded window.
- Any mismatch aborts before authority switch. Failure after switch invokes approved restore.
  Never reopen both source and target for writes.
- Plan 06 candidate already contains `scripts/validate_migration_manifest.py`,
  `scripts/apply_repo_cutover.py`, `scripts/verify_repo_cutover.py` and
  `scripts/restore_repo_authority.py`; cutover cannot add/edit them.
- Immutable inputs: `evidence/monorepo/plan-06-handoff.json`,
  `evidence/monorepo/cutover-approval.json`; final authority evidence:
  `evidence/monorepo/plan-11-final-authority.json`.

## Ordered Packages

### Package 1: Freeze and Revalidate

Prereq: approved Plan 06 handoff. Allowed: source metadata read, locks,
candidate/recovery evidence. No source content edits. Red: changed SHA/ref/LFS/
dirty manifest, expired approval, failed restore. Verify exact Plan 06 commands.
Run `uv run python scripts/validate_migration_manifest.py
evidence/monorepo/plan-06-handoff.json`; expect signature/refs/LFS/path/restore PASS
+ exact candidate SHA. Handoff signed final-cutover manifest.

### Package 2: Promote and Switch Authority

Prereq: Package 1. Allowed: target provider remote/default branch and branch-control
settings only. No tracked-file or candidate edit; root CI/Compose/config must already
sit in signed Plan 06 candidate. Red: candidate mismatch, missing required check or
approved branch-control exception, failed target push, partial authority switch. Promote
exact signed candidate SHA. Record remote response and protection or governance state.
Run `uv run python scripts/apply_repo_cutover.py --handoff
evidence/monorepo/plan-06-handoff.json --approval
evidence/monorepo/cutover-approval.json`; expect target default branch at candidate
SHA, required checks active where supported, approved governance exception where branch
protection is unavailable, no tracked diff.

### Package 3: Archive and Prove

Prereq: Package 2. Mark source remotes archived/read-only. Preserve recovery
copies under retention policy. Reject source pushes. Run target gates. Red: any
source write succeeds, target lacks history/LFS/path, root workflow fails. Handoff:
authority manifest, archive proof, QA report, incident contacts.
Run `uv run python scripts/verify_repo_cutover.py --manifest
evidence/monorepo/source-manifest.json --authority
evidence/monorepo/plan-11-final-authority.json --require-archived`; expect target
authority PASS, every source archived/read-only + remotes/docs/CI resolving target.

## Concrete Steps

1. Verify plan already `Active` inside final candidate after Plan 06 preliminary
   handoff, approval, branch + red baseline. Verify immutable candidate SHA.
2. Verify final Plan 06 signatures. Confirm source remotes frozen. Recapture refs/SHAs.
   Abort on any manifest difference.
3. Restore-test recovery copies. Re-run object/LFS/private/secret/path scans.
4. Push exact candidate to target. Apply default branch, required checks and protection
   where supported. If provider protection is unavailable, record approved governance
   exception.
5. Switch documented clone/CI/release authority to target in one maintenance window.
6. Archive source repos. Prove writes rejected + all links/remotes point to target.
7. Run root/backend/frontend/docs gates + independent QA.

## Validation

- Source: exact Plan 06 ref/status/LFS commands. Results equal signed manifest.
- Candidate: `git rev-parse HEAD`, `git fsck --full --no-reflogs --unreachable`,
  `git lfs fsck`. Expect signed SHA, zero missing/unapproved objects.
- Target: `git ls-remote <target>` plus provider API evidence. Default branch resolves
  descendant of exact candidate SHA. Branch protection applies where supported; current
  private monorepo uses approved governance controls because provider protection is
  unavailable.
- Root: `docker compose config`, `docker compose build`. Applicable backend,
  frontend, contract + docs checks pass, zero unexplained skips.
- Independent QA: immutable target SHA, archive/write-rejection + restore evidence.
- Independent QA report `docs/role-reviews/plan-11-<candidate-sha>.md` binds candidate SHA, signed
  final-authority digest + before/after provider-setting snapshots. Every
  correction reruns full cutover/archive/write-denial/restore suite on one target.

## Recovery

Before switch: abort; unlock unchanged source authority only after signed abort.
After switch: freeze target writes, run `uv run python
scripts/restore_repo_authority.py --authority <path> --target
source|monorepo`, then verify selected default branch SHA, source archive state,
branch-control evidence + CI clone URL. Success needs exactly one writable authority
+ zero accepted writes during freeze. Keep failed candidate/logs in encrypted
quarantine max 30 days, then record destruction.

## Artefacts and Interfaces

Plan 06 handoff, final source/candidate/target manifests, approval, provider API
responses, protection or governance evidence, archive proof, scan/gate output,
restore report.

## Final Evidence

Exact source/candidate/target SHAs, commands/results, authority + archive state,
QA disposition, recovery outcome, changed files, skipped checks, residual risk.
