# Repository governance

Truth source for agent/dev branch, commit, push, PR and cleanup flow. Read before code work. Local `AGENTS.md`, when present, adds project rules.

## Branch roles

`develop` is where work lands. `release` is what packages are built from. `main`
holds production code only and receives `release` at go-live. Agents operate
between a feature branch and `develop` and go no further; a human promotes.

```text
feature branch -> pull request -> develop -> [human] -> release -> [human, go-live] -> main
```

A hotfix branches from `main` at the release tag it must repair and merges into
neither `develop` nor `release`, so an urgent fix does not drag unreleased work
with it. It is not packaged by CI. Returning it to `develop` is manual, at the
developer's discretion. The whole path is a human act; agents do not open it.

```text
main@<release tag> -> hotfix/<slug> -> built outside CI -> merged back by hand, later
```

## Non-negotiable flow

1. Inspect before edit:
   - `git status --short --branch`
   - `git diff`, `git log --oneline -10`, `git worktree list`
   - `git fetch --prune origin`
   - `git branch -vv --all`, open PRs, remote heads
2. Keep unrelated user changes. Never reset, checkout, delete, overwrite, stage files not owned by current task. Stop on direct conflict.
3. Never dev or commit on `main` or `develop`. Make feature branch: `feat/<slug>`, `fix/<slug>`, `chore/<slug>` or `docs/<slug>`.
4. Base branch on current `origin/develop`. Reconcile remote changes before code edits. No force-push. No rewrite of published history.
5. Commits atomic. Stage one coherent change only. Use Conventional Commits. Never add secrets, AI trailers, unrelated files.
6. Plan, implement, verify. Read callers and shared code first. Add focused regression tests for defects and migrations.

## Pre-push gate

Run full local checks once after final changes. Push only after all pass. Match `.github/workflows/app-ci.yml` versions and commands.

- Backend: disposable DB verify, API contract verify, Ruff lint, Ruff format check, mypy, full pytest with `.env.test` and `PYTEST_FAIL_ON_SKIP=1`.
- Frontend: contract check, ESLint, TypeScript, tests, Prettier, build. Run browser harness when runtime, Compose or frontend integration changes.
- Repository: docs validation, schema-reference validation, Compose config/build.

Focused checks help iteration. Never replace final gate. Push once after gate. If hosted CI fails: inspect logs, fix in new atomic commit, rerun local gate, push. Do not rerun unchanged CI.

## PR and merge

1. Push feature branch with `git push -u origin <branch>`.
2. Make PR to `develop` with summary, validation commands/results, migration notes, residual risks. Use `gh`. Never open a PR against `main`.
3. Review whole diff and every commit from `origin/develop`, not only latest commit. Get independent review.
4. Merge only when required hosted checks pass, review has no unresolved findings, branch up to date, no hidden skips remain. Use merge commit. Do not bypass checks.
5. If other feature branches exist, inventory their unique commits before deletion. Merge or explicitly keep every useful change. Never delete unmerged work.

## Post-merge cleanup

1. `git fetch --prune origin`.
2. Switch local `develop`; update with `git pull --ff-only`.
3. Verify local `develop` equals `origin/develop`, tests/CI result recorded, no open duplicate PRs, no stale remote feature branches.
4. Delete merged local branches with `git branch -d <branch>` and merged remote branches with `git push origin --delete <branch>` when PR tooling did not.
5. Remove merged worktrees only after confirming clean, merged state. Keep unrelated untracked user files. Report them.

## Safety rules

- `main` is off limits to agents: no commit, no push, no PR against it, no merge into it.
  Promotion from `develop` to `main`, and from `main` to `release`, is a human act.
- No direct push or commit to `develop` either. It receives work only through a
  reviewed PR from a feature branch.
- No force-push, `git reset --hard`, destructive checkout, skipped hooks, bypassed CI.
- Never test against dev DB, generated `db.sqlite3` or production data.
- Build-system changes must keep `pyproject.toml`, `uv.lock`, `Dockerfile` and CI aligned.
- Migration IDs already pushed or merged are immutable. Add compatibility/merge migrations. Never renumber published revisions.
- never push CLAUDE.MD and .gitattributes file into the repo
