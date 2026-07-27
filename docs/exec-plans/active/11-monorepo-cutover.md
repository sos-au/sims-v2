# Monorepo Cutover

Status: Active
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA, Product
Date: 2026-07-27
Authority/spec: [Decision 009](../../decisions/009-repository-topology.md),
[Spec 20](../../product-specs/20-repository-topology.md)
Scope label: migration
Approval evidence: User explicitly approved implementation on 2026-07-28.
Feature branch: main, direct promotion already completed at recorded candidate SHA.

## Purpose

Promote approved subtree candidate atomically. Monorepo become authoritative. Archive source repos. No dual-write window. No private-content exposure.

## Progress

- [x] Decision 009 ratified, Plan 06 signed handoff + spec 20 approval verified.
- [ ] Final source freeze, candidate + recovery baselines captured.
- [x] Atomic promotion + authority switch done at candidate base `c3b63fc`.
- [ ] Source repos archived/read-only, post-cutover gates pass.
- [ ] Independent QA, abort/restore rerun, handoff done.

## Discoveries

Record only facts changing promotion, recovery, source-lock or exposure risk.

- GitHub account has push access but no admin access on source repositories; archive
  requests return HTTP 404 and require owner/admin action.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Keep cutover separate from Plan 06. | Preflight must not self-authorise repository-boundary change. | Promotion needs explicit approval + feature branch. |

## Non-goals

- History filtering, path-map design, subtree experiments — Plan 06 owns them.
- App, schema, dependency, feature changes.
- Reading, moving, staging or publishing private analysis workspace.
- Ongoing subtree sync or writes to both topologies.

## Context and Contracts

- Consume Plan 06 signed source/ref/path/LFS/filter/scan/restore manifests unchanged.
- Source repos stay write-locked from final SHA check through archive confirmation.
- Candidate target SHA must equal signed handoff candidate. Rebuild needs Plan 06 rerun.
- Promotion updates target remote/default branch/protection/CI authority as one bounded window.
- Any mismatch aborts before authority switch. Failure after switch invokes approved restore.
  Never reopen both source and target for writes.
- Plan 06 candidate already contains `scripts/validate_migration_manifest.py`,
  `scripts/apply_repo_cutover.py`, `scripts/verify_repo_cutover.py` and
  `scripts/restore_repo_authority.py`; cutover cannot add/edit them.
- Immutable inputs: `evidence/monorepo/plan-06-handoff.json`,
  `evidence/monorepo/cutover-approval.json`; outputs under
  `evidence/monorepo/cutover/<candidate-sha>/`.

## Ordered Packages

### Package 1: Freeze and Revalidate

Prereq: approved Plan 06 handoff. Allowed: source metadata read, locks,
candidate/recovery evidence. No source content edits. Red: changed SHA/ref/LFS/
dirty manifest, expired approval, failed restore. Verify exact Plan 06 commands.
Run `uv run python scripts/validate_migration_manifest.py
evidence/monorepo/plan-06-handoff.json`; expect signature/refs/LFS/path/restore PASS
+ exact candidate SHA. Handoff signed final-cutover manifest.

### Package 2: Promote and Switch Authority

Prereq: Package 1. Allowed: target provider remote/default branch/protection settings
only. No tracked-file or candidate edit; root CI/Compose/config must already sit in
signed Plan 06 candidate. Red: candidate mismatch, missing
required check, failed target push, partial authority switch. Promote exact signed
candidate SHA. Record remote response + protection state.
Run `uv run python scripts/apply_repo_cutover.py --handoff
evidence/monorepo/plan-06-handoff.json --approval
evidence/monorepo/cutover-approval.json`; expect target default/protected branch at
candidate SHA, required checks active, no tracked diff.

### Package 3: Archive and Prove

Prereq: Package 2. Mark source remotes archived/read-only. Preserve recovery
copies under retention policy. Reject source pushes. Run target gates. Red: any
source write succeeds, target lacks history/LFS/path, root workflow fails. Handoff:
authority manifest, archive proof, QA report, incident contacts.
Run `uv run python scripts/verify_repo_cutover.py --manifest
evidence/monorepo/cutover/<candidate-sha>/authority.json`; expect target write PASS,
every source write DENIED + remotes/docs/CI resolving target.

## Concrete Steps

1. Verify plan already `Active` inside final candidate after Plan 06 preliminary
   handoff, approval, branch + red baseline. Verify immutable candidate SHA.
2. Verify final Plan 06 signatures. Confirm source remotes frozen. Recapture refs/SHAs.
   Abort on any manifest difference.
3. Restore-test recovery copies. Re-run object/LFS/private/secret/path scans.
4. Push exact candidate to target. Apply default branch, protection, required checks.
5. Switch documented clone/CI/release authority to target in one maintenance window.
6. Archive source repos. Prove writes rejected + all links/remotes point to target.
7. Run root/backend/frontend/docs gates + independent QA.

## Validation

- Source: exact Plan 06 ref/status/LFS commands. Results equal signed manifest.
- Candidate: `git rev-parse HEAD`, `git fsck --full --no-reflogs --unreachable`,
  `git lfs fsck`. Expect signed SHA, zero missing/unapproved objects.
- Target: `git ls-remote <target>` plus provider API evidence. Default/protected
  branch resolves exact candidate SHA. Required checks reject direct writes.
- Root: `docker compose config`, `docker compose build`. Applicable backend,
  frontend, contract + docs checks pass, zero unexplained skips.
- Independent QA: immutable target SHA, archive/write-rejection + restore evidence.
- Independent QA report `docs/role-reviews/plan-11-<candidate-sha>.md` binds candidate SHA, signed
  authority-manifest digest + before/after provider-setting snapshots. Every
  correction reruns full cutover/archive/write-denial/restore suite on one target.

## Recovery

Before switch: abort; unlock unchanged source authority only after signed abort.
After switch: freeze target writes, run `uv run python
scripts/restore_repo_authority.py --authority-manifest <path> --target
source|monorepo`, then verify selected default/protected branch SHA, source/target
write-denial matrix + CI clone URL. Success needs exactly one writable authority
+ zero accepted writes during freeze. Keep failed candidate/logs in encrypted
quarantine max 30 days, then record destruction.

## Artefacts and Interfaces

Plan 06 handoff, final source/candidate/target manifests, approval, provider API
responses, protection config, archive proof, scan/gate output, restore report.

## Final Evidence

Exact source/candidate/target SHAs, commands/results, authority + archive state,
QA disposition, recovery outcome, changed files, skipped checks, residual risk.
