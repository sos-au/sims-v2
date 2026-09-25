# Decision 034: Develop and release branch model

Status: Accepted
Date: 2026-09-21
Owner: Lead developer
Approvers: Platform, Product, Security, QA
Amends: [Decision 008](008-desktop-packaging-release-trains.md) — the default
`feature/* -> pull request -> protected main -> tagged release` flow, the statement
that long-lived `dev`/`test` branches are not required, the treatment of `release/*`
as optional, the clauses binding continuous integration and packaging triggers to
`main`, and the signing reference instruction to build from protected `main`.
Related: [Decision 009](009-repository-topology.md)
Approval evidence: accepted by the Lead developer on 2026-09-25. Raised 2026-09-21
from an instruction to stop developing on `main` and build packages from a dedicated
release branch; branch roles and the hotfix path were settled by the owner on
2026-09-25. Sign-off from the named approvers is not separately recorded and remains
outstanding.

## Decision Requested

Decision 008 puts every merge on protected `main` and derives both continuous
integration and desktop packaging from it. Replace that with a three-branch model
separating integration from release.

## Proposed Direction

- `develop` is the integration branch. Feature branches open pull requests into it.
- `release` is the sole packaging source. Desktop packages and release-candidate
  tags come from `release` and nowhere else.
- `main` holds production code only. `release` merges into it at go-live, so
  `main` records what is live rather than what is in progress. Nothing is
  developed on it and nothing builds from it.
- A hotfix branches from `main` at the release tag it repairs, never from
  `develop` or `release`, and merges into neither. Merging one into `release`
  would drag whatever unreleased work sits there into an urgent fix.
- A hotfix is therefore not packaged by CI. `desktop-release.yml` only accepts a
  tag descending from `release`, and a hotfix by definition does not. Hotfix
  packages are built outside CI when needed.
- Returning a hotfix to `develop` is manual, at the developer's discretion and
  timing. Nothing automates it.
- Application CI runs on push to `develop` and on every pull request regardless of
  target branch, so work entering `release` through a pull request is still gated.
- Desktop development packages build on push to `release`.
- Release-candidate tags must name a commit that is an ancestor of `release`.
- Stable promotion is unchanged. It reads a completed release-candidate run and
  republishes those exact bytes, and never referenced a branch.
- `develop` and `release` should require pull requests. They cannot: this
  account's plan refuses branch protection and rulesets on a private repository,
  so the rule is enforced by convention in `REPO_GOVERNANCE.md` alone.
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
- Branch protection would be load-bearing, and is unavailable. A direct push to
  `release` produces a signed package from code no gate has seen, and nothing
  server-side prevents it. This is the model's weakest point until the account
  plan changes.
- Three long-lived branches must be watched and kept from drifting apart.
- `packaging/README.md` and `REPO_GOVERNANCE.md` described the `main` trunk. Both
  have since been amended to match this model.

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

- **An off-CI hotfix package cannot currently be legitimate.** `build_desktop.py`
  refuses an `rc` or `stable` package that is not signed, so a manual build can
  only use the `development` channel, which is labelled `UNSIGNED-TEST` and
  expires after seven days. [Decision 008](008-desktop-packaging-release-trains.md)
  says such a package "is not a stable tag, public release asset, production
  deployment or approved input for production data". A hotfix is by definition a
  production deployment. Either Decision 008 gains a hotfix channel, or hotfix
  packages are signed through some path, or hotfixes cannot ship as packages.
- A hotfix package built outside CI has no SBOM, provenance, checksum manifest or
  packaged-migration verification. The build that repairs production would carry
  less evidence than a routine development build.
- A hotfix left unmerged is invisible to integration. Until a developer merges it,
  `develop` can ship a release that silently reverts the fix. Nothing detects this.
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

Those changes merged on 2026-09-21, four days before this record was accepted, so
the model ran unauthorised in the interim. `packaging/README.md` and
`REPO_GOVERNANCE.md` have since been amended to match.
