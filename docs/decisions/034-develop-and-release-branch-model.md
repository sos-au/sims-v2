# Decision 034: Develop and release branch model

Status: Draft
Date: 2026-09-21
Owner: Lead developer
Approvers: Platform, Product, Security, QA
Amends: [Decision 008](008-desktop-packaging-release-trains.md) — the default
`feature/* -> pull request -> protected main -> tagged release` flow, the statement
that long-lived `dev`/`test` branches are not required, the treatment of `release/*`
as optional, the clauses binding continuous integration and packaging triggers to
`main`, and the signing reference instruction to build from protected `main`.
Related: [Decision 009](009-repository-topology.md)
Approval evidence: none. Raised 2026-09-21 from an instruction to stop using `main`
and build packages from a dedicated release branch.

## Decision Requested

Decision 008 puts every merge on protected `main` and derives both continuous
integration and desktop packaging from it. Replace that with a three-branch model
separating integration from release.

## Proposed Direction

- `develop` is the integration branch. Feature branches open pull requests into it.
- `release` is the sole packaging source. Desktop packages and release-candidate
  tags come from `release` and nowhere else.
- `main` ceases to be the trunk. Nothing builds from it and nothing merges to it.
- Application CI runs on push to `develop` and on every pull request regardless of
  target branch, so work entering `release` through a pull request is still gated.
- Desktop development packages build on push to `release`.
- Release-candidate tags must name a commit that is an ancestor of `release`.
- Stable promotion is unchanged. It reads a completed release-candidate run and
  republishes those exact bytes, and never referenced a branch.
- Both `develop` and `release` are protected and require pull requests. A direct
  push to `release` would otherwise build a package from code no gate has seen.
- SemVer, tag format, signing obligations, channel labels and the prohibition on
  rebuilding for stable promotion all carry over from Decision 008 unchanged.

## Alternatives Considered

- **Keep Decision 008 unchanged.** Trunk-based development on `main` is simpler, has
  fewer protected refs to configure, and is already documented. Rejected by the
  instruction that `main` is no longer to be used.
- **Two branches: `main` for integration, `release` for packaging.** Retains the
  existing CI trigger and adds only the packaging split. Rejected for the same
  reason; it keeps `main` in daily use.
- **Release from `release/*` branches per version, as Decision 008 already permits.**
  Matches the existing record without amendment, but creates a new protected branch
  per release line and leaves the ancestry check pointing at `main`. Rejected as
  higher standing overhead than one long-lived `release` branch.
- **Tag directly from feature branches.** Removes a merge step. Rejected outright:
  it destroys the guarantee that released code passed integration.

## Consequences

- A change reaches users only via `develop` then `release`. There is no path from a
  feature branch to a package that skips integration.
- `git fetch origin release` runs inside the release workflow's source check, so the
  branch must exist on the remote before any release-candidate tag is pushed.
- Branch protection is load-bearing, not advisory. Without a pull-request requirement
  on `release`, a direct push produces a signed package from ungated code.
- Two protected branches must be configured, watched and kept from drifting apart.
- `packaging/README.md` and `REPO_GOVERNANCE.md` describe the `main` trunk and need
  amending to match. Neither is amended by this record.

## Migration Impact

- No database schema, migration or API surface is affected. This record changes
  repository topology and workflow triggers only.
- `develop` and `release` must be created from the current `origin/main` tip and
  protected before the workflow change merges. Merging first leaves both continuous
  integration and packaging with no branch to trigger on.
- Open pull requests target `main` and need retargeting to `develop`.
- Existing release-candidate tags stay valid; they are immutable and already built.
- On acceptance, Decision 008 gains the reciprocal `Amended by:` backlink this
  record's `Amends:` field requires. That backlink is deliberately not added while
  this record is `Draft`, because the index defines `Amended by:` as naming an
  accepted amendment.

## Open Questions

- What becomes of `main`: retired in place, archived, or deleted? This record does
  not decide it.
- Does `release` merge back into `develop` after a release, or does `develop` always
  lead? Unresolved, and it determines how hotfixes behave.
- What is the hotfix path for a defect found in a shipped package while `develop`
  carries unreleased work?
- Should the pull-request trigger in application CI be narrowed to `develop` and
  `release`, rather than running on every pull request regardless of target?

## Status of Implementation

The workflow changes were made before this record existed, on branch
`ci/packaging-from-release-branch`:

- `.github/workflows/app-ci.yml` — push trigger moved from `main` to `develop`.
- `.github/workflows/desktop-development.yml` — push trigger moved from `main` to
  `release`.
- `.github/workflows/desktop-release.yml` — source ancestry checked against
  `origin/release`.
- `.github/workflows/desktop-stable-promotion.yml` — unchanged; it holds no branch
  reference.

Those changes are unmerged. This record is `Draft` and authorises nothing until
approved.
