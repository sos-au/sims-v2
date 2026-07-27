# Decision 009: Repository Topology

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Platform, QA
Approval evidence: Legacy accepted baseline; ratification pending under 2026-07-27 gate

## Decision Requested

Pick repo layout before release automation and cross-contract work make separate-repo coordination cost blow up.

## Recommendation

Go one monorepo before more implementation:

```text
sims/
  apps/backend/
  apps/frontend/
  docs/
  packages/api-contracts/
  scripts/
  .github/
  docker-compose.yml
```

Keep legacy v1 source and private analysis outside published app tree. Keep path-specific instructions and CI jobs inside monorepo.

Topology recommendation only, not permission to move current worktrees. Prep stay non-destructive until dirty changes checkpointed and history-preserving migration explicitly authorised.

## Clarification: Current Three-Repo State

Three-repo structure not preferred long-term for SIMS packaging, release management or contract safety. Interim state, may stay while docs/backend/frontend worktrees dirty and migration planned.

Here backend schema/migrations, frontend contracts, docs, fixtures and signed offline release bundles tightly coupled. History-preserving monorepo stronger default: one coordinated version, one release manifest, atomic API/schema/UI changes, one CI/release graph. Separate repos better only if teams need independent release cadence, access boundaries, ownership or deployment lifecycles. Revisit decision if those change.

## Selected Migration Mechanism: Git Subtree

Use Git subtree to import three source repos into approved monorepo paths. Subtree copies each repo content and commit history into target, so monorepo get ordinary files, ordinary branches, one reviewable history. No nested repos, no gitlink pointers.

Imports use approved frozen source refs, no `--squash`, so source provenance survive:

```text
git fetch --no-tags <backend-remote> <approved-commit-sha>
git subtree add --prefix=apps/backend <approved-commit-sha>
git fetch --no-tags <frontend-remote> <approved-commit-sha>
git subtree add --prefix=apps/frontend <approved-commit-sha>
git fetch --no-tags <published-docs-source> <approved-commit-sha>
git subtree add --prefix=docs <approved-commit-sha>
```

Run commands only in disposable staging after dirty-worktree recovery, path-map approval and source manifest capture. `sims-docs/critical-analysis/` never enters published docs subtree. Unsquashed subtree import keeps history, so docs use isolated published-only filtered source/ref before subtree command; source worktree never filtered or changed in place. Scan every imported commit/object for excluded paths, secrets and generated data before atomic promotion. Manifest records each original source/ref SHA, filtered source/ref SHA where applicable, filter recipe/version, old-to-new commit map and resulting subtree merge commit; no claim filtered history keeps original commit IDs. Approved integration ref not only retained provenance: required source branches and tags recorded as namespaced migration refs only when filtered and approved for publication; original source refs — especially docs refs with private material — stay manifest-only, outside published object database. Only collision-checked release tags recreated at monorepo root.

Fetch uses `--no-tags`, exact immutable SHAs, isolated object store. One-argument subtree form consumes verified commit already local; no source tag auto-imported into target before tag review.

Scan metadata privacy separately from file content: commit messages, author/committer fields, path names, historical rename aliases, content fingerprints, rewritten history metadata. Any possible private alias or fingerprint fails import until resolved.

Record original annotated and lightweight tag names, object/commit SHAs and signatures with old-to-new commit/tag map. `--no-tags` means no tag type implicitly imported: every tag explicitly mapped for recreation or recorded as excluded. Root release tags recreated only after collision review at mapped monorepo release commit, and re-signed for monorepo; original tag signature not claimed to survive subtree rewriting.

Migration one-way after acceptance: source repos go read-only or archived, monorepo becomes authoritative. No ongoing two-way subtree sync in design. `git subtree split` stays available for explicitly approved future extraction, not normal development.

Subtree beats submodules here: keeps independent source history while giving required monorepo behaviour — one checkout, ordinary cross-stack commits, readable pull requests, repo-wide search, shared CI, atomic API/schema/frontend/docs changes. Cost: migration complexity, bigger history, stricter path ownership — preflight plan controls those.

## Why

- API/schema/frontend/docs changes land atomically.
- One version/release/tag covers app and migration state.
- Shared fixtures and generated contracts cannot drift silently.
- Desktop packaging builds one coordinated release.
- Local onboarding uses one Compose command.

## Trade-off

Monorepo raises CI path filtering and access-control complexity. Small team plus tightly coupled API/UI/schema changes make that cost lower than three-repo coordination. Split repos can return later if teams, security boundaries or independent release cadence justify it.

## Acceptance

- History and ownership preserve existing code provenance.
- Backend/frontend/docs move in atomic staged changes.
- CI path filters still run contract and integration gates for cross-cutting changes.
- No secrets, customer data or private analysis enter published tree.

## Alternatives and Impact

- Keep three repos forever: less migration effort now, but more contract/release drift and harder signed offline bundle coordination.
- Move only backend/frontend to monorepo, keep docs separate: cuts code drift but leaves requirements, fixtures and release evidence split.
- Git submodules from new parent repo: rejected. Submodules do preserve independent repo history, access control and exact child SHAs in release manifest — real advantages. But they make no monorepo: API, schema, frontend and docs changes still need separate child commits then parent pointer commit. Parent can pin coherent snapshot, but unadvanced pointer can still ship stale child code unless CI checks intended branch/commit alignment.

  Submodules also add detached-HEAD and nested checkout workflows, need recursive clone/update handling in onboarding and CI, keep cross-repo PR review/search fragmented, and complicate generated-contract builds even though generation stays technically possible from pinned checked-out children. Defensible when independent access control or release cadence is firm requirement. Not firm for SIMS now, so submodules keep polyrepo coordination costs and add pointer and tooling costs. Plain three-repo operation is cheaper deferral; revisit submodules only if access segregation becomes accepted constraint.
- Recommended monorepo via Git subtree: needs history-preserving migration, CI path filtering, ownership rules and explicit exclusion of private analysis.

Migration impact: checkpoint dirty worktrees, retain repo history, review remotes and branch protection, exclude private/legacy material from published tree. Open risk: independent access or release needs may later justify split — that needs new decision, not silent divergence.

Migration handoff needs non-destructive dry-run path map, checkpoint/recovery copy, abort decision, restore rehearsal, post-import Git history/remote/CI review, ownership map and signed handoff evidence. Failed dry-run or import aborts before any repo boundary change; three source repos stay usable.