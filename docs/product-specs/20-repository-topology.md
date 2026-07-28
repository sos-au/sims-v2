# Repository Topology and Contract Delivery

Status: Approved
Owner: Lead developer
Approvers: Architecture, Platform, QA, Security
Last reviewed: 2026-07-28
Approval evidence: User explicitly approved Plan 06/11 implementation on 2026-07-28.
Supersedes:
Superseded by:
Primary scope label: reliability
Domain labels: repository, Git, CI, contracts, migration
Target phase: Before release automation
Authority: [Decision 009](../decisions/009-repository-topology.md),
[Plan 06](../exec-plans/completed/06-monorepo-migration-preflight.md),
[Plan 11](../exec-plans/completed/11-monorepo-cutover.md)

## Outcome

Backend, frontend, contracts, migrations, docs change atomic. Release from one versioned source. Keep path-specific quality gates.

## Authority

- Decision 009 Accepted and ratified by explicit user approval on 2026-07-28.
- Exec plans: `exec-plans/completed/06-monorepo-migration-preflight.md` and
  `exec-plans/completed/11-monorepo-cutover.md`.
- Migration need explicit repo-boundary approval.

## Implementation Status

- Done: Plans 06/11 completed history-preserving subtree migration and cutover.
- Current authority: monorepo `main` at `e11f0cc87d336d0d55ad64f04d05a69b1a9c1705`.
- Source repositories are archived/read-only with final source heads recorded in
  `evidence/monorepo/source-manifest.json`.
- Branch protection is unavailable on the current private GitHub plan; approved
  governance controls apply until provider enforcement is available.
- Remaining outside migration: full path-specific app quality gates, generated
  contract versioning, fixture publication and release automation under Plans 00,
  05 and 14.

## Scope

- In: history/provenance, subtree import, root Compose/CI, ownership, cutover.
- Out: app behaviour changes, private analysis publication, ongoing subtree sync.

## Contracts

- Source worktrees unchanged during preflight.
- Private analysis, secrets, generated data, unreachable private objects never enter target Git/LFS storage.
- Evidence exact source SHAs, filter maps, tags, LFS OIDs, dirty-path dispositions.
- Failed checks leave three source repos usable. Accepted cutover archives or locks them before monorepo authority starts.

## Acceptance

- [x] Monorepo migration keeps history and ownership.
- [ ] Path-specific CI still runs cross-cutting API/client/database tests.
- [ ] Generated OpenAPI/types versioned with source changes.
- [ ] Docker, local fixture, release commands run from repo root.
- [x] Private analysis and customer/legacy data stay outside published tree.
- [x] Dirty, ignored, untracked paths have imported/recovery-only/excluded dispositions with verified restore.
- [x] Source write lock, subtree SHA, target object/LFS scan, atomic promotion evidence pass.

## Test First

- Dry-run must fail for private aliases, secrets, missing LFS payloads, shallow or partial history, path collisions, changed source SHA, broken CI paths.
- Restore rehearsal must reproduce approved dirty paths without reading excluded private content.

## Implementation Plan

1. Plan 06 Package 1: inventory/recovery only; no source mutation. First red = restore
   hash mismatch. Evidence `evidence/monorepo/source-manifest.json` + restore report.
2. Plan 06 Packages 2/3: isolated full clones, filtered refs, exact-SHA unsquashed
   subtree dry-run. No source worktree/private-content access. Commands and expected
   results come from signed `evidence/monorepo/plan-06-handoff.json`.
3. Run `scripts/validate_migration_manifest.py`, history/object/LFS/private/secret/
   path/CI/runtime gates. Any missing object, fingerprint or collision = abort.
4. After preliminary Plan 06 handoff, approve Plan 11; create branch/red evidence,
   set tracked plan `Active`, then recapture/retest/sign final Plan 06 candidate.
5. Run `scripts/apply_repo_cutover.py` against final handoff/approval; no tracked edit.
6. Run `scripts/verify_repo_cutover.py`; hand off one writable authority, archived
   sources, target SHA/branch-control and signed recovery evidence.

## Verification

- Staging root: `git fsck --full --no-reflogs --unreachable`, `git lfs fsck`,
  `git status --short`; no corrupt/missing/private objects or unexplained paths.
- Staging root: exact `git fetch --no-tags <remote> <approved-sha>` and
  `git subtree add --prefix=<path> <approved-sha>` commands from Decision 009;
  resulting prefix/history matches manifest.
- Docs: planned `uv run python scripts/validate_docs.py docs`; links/status/
  authority/coverage pass.
- Root: `docker compose config`, `docker compose build`; backend/frontend contract
  gates run for cross-cutting change.
- Independent QA: restore, abort, post-promotion authority checks.

## Recovery

Before promotion: discard staging, use unchanged source repos. After promotion: restore signed source snapshots and target backup only via approved incident procedure. Never resume silent writes in both topologies.

## Final Evidence

Source/target SHAs, filter maps, tag/LFS manifests, scans, restore/abort evidence, cutover approval, CI results, QA disposition, residual risk.
