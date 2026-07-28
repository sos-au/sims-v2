# Monorepo Migration Preflight

Status: Completed
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA
Date: 2026-07-27
Scope label: migration
Approval evidence: User explicitly approved implementation on 2026-07-28.
Feature branch: main, direct promotion already completed at recorded candidate SHA.
Authority: `decisions/009-repository-topology.md`,
`product-specs/20-repository-topology.md`
Phase: Implementation and post-cutover evidence

## Purpose

Prove history-preserving Git subtree migration, private-content exclusion, recovery, atomic cutover — before repo authority change.

## Progress

- [x] Target topology + subtree direction documented.
- [x] Spec 20 approved; repo-boundary change explicitly authorised.
- [x] User approved implementation on 2026-07-28.
- [x] Source/recovery manifests + restore dry-run done.
- [x] Filtered-source/subtree dry-run + scans done.
- [x] Independent QA/rerun done.
- [x] Cutover handoff approved; promotion executed under Plan 11.

## Discoveries

- Source repos hold dirty, ignored, untracked work. Each need explicit imported/recovery-only/excluded disposition.
- Docs history need published-only filtering. Path exclusion alone miss aliases, metadata, fingerprints.
- Git subtree give monorepo files/history. Ongoing two-way sync rejected.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Use unsquashed exact-SHA Git subtree import. | Keep provenance and normal monorepo workflow. | No submodules, no ongoing subtree sync. |
| 2026-07-27 | Keep private analysis outside filters/scans/target objects. | Published history must not expose private content. | Docs use isolated published-only source/ref. |

## Non-goals

- App/schema/package changes.
- Editing, staging, filtering, publishing private analysis.
- Two-way writes after cutover.
- Promotion during this prep plan.

## Context and Contracts

- Consume Plan 00 Package 1 signed current-command and docs-validator handoff only;
  no dependency on Plan 00 post-cutover packages.
- `sims-backend`, `sims-frontend`, `sims-docs` stay separate Git repos.
- Each repo hold uncommitted work that must stay intact.
- Private analysis workspace is internal reference. Excluded from published-tree
  migration. Never inspect, edit, stage or push in this plan.

## Ordered Packages

| Package | Allowed/no-touch | Red evidence and handoff | Depends |
|---|---|---|---|
| 1. Inventory/recovery | Read source metadata/published paths; write encrypted recovery/manifests. Never read private content or mutate source. | Dirty/ref/tag/LFS classification, restore hash mismatch test; signed restore report. | None |
| 2. Published source | Disposable full clones, filter recipes/maps/scans. No source worktree filtering or private refs/OIDs. | Alias/fingerprint/secret/shallow-history failures; exact immutable source SHAs. | Package 1 |
| 3. Subtree dry-run | Disposable target, exact-SHA fetch/subtree, Plan-00-signed relocation-only CI/runtime path wiring plus cutover/restore scripts. No quality semantics change or target promotion. | Collision/object/LFS/link/relocation/script dry-run failures; candidate SHA, script hashes/tests and scan set. | Package 2 + Plan 00 Package 1 handoff |
| 4. Handoff | Evidence/QA/abort recommendation only. No repository-boundary change. | Restore/abort rerun and independent QA; separate cutover plan input. | Package 3 |

## Preparation Controls

- Record each repo current branch, remote, recent history, dirty paths.
- List all needed refs, tags, submodules, Git LFS pointers/objects, remote-tracking branches. Verify each sit in recovery/import manifest before any path mapping.
- Verify and transfer every Git LFS object reachable from approved filtered refs to target. Then checkout and hash each target payload against its source OID. Private/unreachable LFS OIDs excluded; pointer-only migration not accepted. Use isolated target LFS storage; inventory all transferred OIDs after migration. Shared storage not accepted.
- Confirm no secrets, generated databases, uploads or private analysis enter published history.
- Define target paths before moving files:
  - `apps/backend/`
  - `apps/frontend/`
  - `docs/`
  - `packages/api-contracts/`
  - `scripts/`
  - `.github/`
- Define history-preserving import method per repo.
- Use Git subtree without `--squash` from exact approved frozen commit SHAs fetched with `--no-tags`. Record each subtree source/SHA/prefix in import manifest. No two-way subtree sync after promotion.
- Prep docs subtree from isolated published-only filtered source/ref. Never run history filtering or subtree import against source worktree holding private analysis.
- Use path-filtered history import. Scan every imported commit/object for excluded paths, secrets, generated data. Current-tree exclusion alone not enough.
- Use full-history staging clones. Reject shallow repos, missing history boundaries, partial/promisor clones, replace refs or graft state before exact-SHA subtree import. Verify all reachable objects exist locally.
- Resolve symlinks before copy or packaging. Reject paths escaping source root or target allow-list. Test archive/CI traversal cases.
- Reject nested `.git` dirs, Git objects/refs, metadata from target paths. Scan post-import tree and archive for leftover Git metadata.
- Audit every target Git object — unreachable objects and pack contents too — before promotion. Fail closed on excluded paths, private fingerprints, secrets or generated data found outside reachable refs.
- Build full source-to-target path map before import. Fail closed on duplicate target paths, case-folding collisions, illegal names, overwrites.
- Scan published source/recovery material in plaintext before encryption. Scan every final import/archive payload before approval. After controlled restore, rescan plaintext to prove encryption hid no secrets, generated data or excluded paths. Keep scan manifest with migration evidence. Keep any private-analysis recovery copy outside migration scans; record only exclusion metadata, never contents.
- Run imports in disposable staging outside target root. Purge/quarantine failed
  staging before retry. Candidate eligible for later atomic promotion only after
  all scans/checks/reviews. This plan never promotes. Quarantine encrypted,
  access-controlled, re-scanned, max 30 days, destroyed with evidence.
- Define root-level Git ignore, instructions, Compose entrypoint, CI path filters — including `.DS_Store`, generated databases, uploads, local artefacts.
- Define ownership and path-specific quality gates.
- Store recovery copies encrypted, access limited to migration owner. Record secret exclusions, retention, destruction evidence. Never put dirty secrets or private data in unprotected recovery location.
- Freeze each source repo at declared capture point before copying dirty work. Rehash manifest and contents right after capture. Any source change or hash mismatch aborts copy and needs new capture point.
- Recheck source refs/SHAs before each subtree import and handoff. Any change aborts
  candidate and needs new capture.
- Lock source branches/remotes read-only from final manifest capture through cutover
  handoff. Preliminary dry-run uses immutable mirrors. Attempted post-final write/SHA
  change aborts candidate.

## Concrete Steps

1. Approve plan, create feature branch, capture inventory/restore red baseline and
   set plan `Active` before recovery/staging writes.
2. Classify all refs/tags/LFS/dirty/ignored/untracked paths; create and restore-test
   published recovery copies without reading excluded private content.
3. Snapshot immutable full mirrors for preliminary candidate; source stays writable.
4. In disposable full clones, apply approved dirty checkpoint/patch, filter docs to
   published-only history, record old/new maps and capture exact import SHAs.
5. Scan filtered commits/metadata/objects/LFS; fail on private aliases/fingerprints,
   secrets, generated data, missing objects or path collisions.
6. Fetch exact SHAs with `--no-tags`; run unsquashed subtree adds in disposable
   target prefixes. Do not promote.
7. Apply only Plan 00 signed CI/runtime path-relocation map; no gate/command semantic
   change. Add/hash/test `validate_migration_manifest.py`, `apply_repo_cutover.py`,
   `verify_repo_cutover.py`, `restore_repo_authority.py` inside candidate. Run target
   object/LFS/link/docs/CI/Compose gates and recovery/abort dry-runs.
8. Independent QA signs preliminary handoff. Approve Plan 11, create branch/red
   baseline and set tracked Plan 11 `Active` before final candidate capture.
9. Lock source writes; recapture SHAs/manifests; rebuild candidate including Active
   Plan 11; rerun full gates and sign final handoff or abort. After lock, checkpoint
   updates use signed external `evidence/monorepo/cutover/<candidate-sha>/progress.json`;
   no frozen-source edit.
10. Independent QA reruns full suite on final candidate SHA/final-handoff digest and
    appends PASS or abort. Plan 11 cannot promote preliminary-reviewed bytes.

## Migration Preconditions

- User explicitly authorises repo-boundary changes.
- Current dirty work checkpointed, or equivalent recovery copy exists.
- Classify every dirty, ignored, untracked path as imported, recovery-only or excluded before hashing. Hash only approved published paths and metadata. Record private-analysis and secret paths as exclusion metadata without reading contents. Restore and compare approved manifests, file modes, symlink targets, ignored paths, untracked paths before approval.
- Dirty work represented by approved checkpoint commit or verified patch applied to disposable source clone before immutable import SHA captured. Subtree consumes that SHA. Source worktrees stay unchanged. Missing or misclassified dirty paths abort subtree import. Recovery-only secrets and generated data never enter subtree input.
- Target root repo and remote ownership confirmed.
- Import dry-run lists every moved path, excludes private analysis.
- Subtree dry-run verifies source commit/ref, target prefix, imported provenance, no nested `.git`/gitlink entries before promotion.
- Backend, frontend, docs changes pass applicable checks before import.
- Post-import history, working-tree contents, remotes, CI paths reviewed.
- Recovery copy restored successfully before import approval. Failed path-map, history, private-tree or CI checks abort migration and leave all three source repos unchanged.
- Handoff requires later cutover plan to keep sources write-locked, promote candidate
  atomically, archive source repos, capture final SHAs and verify no further pushes.

## Prohibited During Preparation

- Do not move or delete nested `.git` dirs.
- Do not commit, push, reset or clean any source repo. Checkpoint commits allowed only in disposable staging clones, never pushed, always recorded in import manifest.
- Do not stage private analysis workspace.
- Do not copy production data, secrets, generated databases or uploads.

## Exit Criteria

Migration commands and path mapping reviewable, all dirty work recoverable, dry-run proves private analysis stay outside published history. Signed evidence manifests cover secret/generated-data scans, imported history objects, recovery restore hashes, path-map collision checks, symlink resolution, CI/path-filter checks, and pre/post preservation of branches, remotes, refs, dirty paths, index state, ignored/untracked files, LFS objects, submodules. Evidence manifests verify trusted signing keys, key rotation, revocation; untrusted or unverifiable manifests fail closed. Any failed or missing gate aborts. No repo boundary change in this prep phase.

## Validation

- Source/staging: `git rev-parse --is-shallow-repository` must be `false`;
  `git fsck --full --no-reflogs --unreachable` and `git lfs fsck` report no missing/
  corrupt/unapproved objects.
- Import: `git fetch --no-tags <remote> <approved-sha>` then
  `git subtree add --prefix=<target> <approved-sha>`; resulting tree/history equals
  signed map. Exact command per source appears in handoff.
- Manifest: planned `uv run python scripts/validate_migration_manifest.py
  <manifest>`; refs/tags/filter/LFS/dirty/path hashes and signatures pass.
- Docs: Plan 00 Package 1 `uv run python scripts/validate_docs.py sims-docs` in
  current docs repo, then candidate `uv run python scripts/validate_docs.py docs`;
  links/status/
  authority/coverage pass, no private fingerprint.
- Runtime: `docker compose config`, `docker compose build`; backend/frontend/docs
  gates and generated contracts pass from candidate root. Canonical docs validator
  passes. Pre-existing app failures may remain only when signed Plan 00 baseline
  proves identical result/no regression; new/cross-cutting gate failure aborts.
- Security: secret/private fingerprint, symlink, archive, Git-metadata tests.
- Recovery: restore source snapshots, discard staging, prove abort leaves source repos usable.
- Independent QA: reviewer verifies evidence, cannot alter migration output.

## Recovery

Before promotion: delete/quarantine failed staging, continue from unchanged, write-locked source repos. Restore approved published paths from encrypted recovery copies and verify hashes. Any source SHA change restarts capture. Cutover recovery belongs to separately approved active migration plan.

## Artefacts and Interfaces

Source/ref/dirty-path manifests, filter recipe and commit map, subtree commands, tag/LFS maps, object/secret scans, path map, restore report, CI results, ownership map, signed handoff.

## Final Evidence

Completed checklist, exact commands/results, source/target SHAs, changed docs, independent QA disposition, skipped checks, residual risks, explicit promotion/abort decision.
