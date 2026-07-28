# Monorepo Cutover Verification

Date: 2026-07-28
Verified candidate base: `c3b63fc`; final target: `e11f0cc`
Disposition: Repository migration PASS; source repositories archived/read-only;
application release readiness not claimed.

## Provenance and Exclusions

- Unsquashed subtree tree hashes equal backend, frontend and docs import trees.
- Reachable histories: backend 115 commits including filtered/security checkpoint,
  frontend 137 commits, docs 22 commits including public planning checkpoint.
- Backend old-to-new SHA map retained in `backend-commit-map.txt`.
- `git fsck --full --no-reflogs --unreachable`: PASS.
- Reachable path/content searches found no operational member seed SQL, private
  analysis tree, database/sidecar, `.DS_Store` or nested Git metadata.
- Current-tree scans found no database/sidecar, `.DS_Store` or private analysis files.
- No tags, submodules, `.gitattributes` or LFS pointers found. `git-lfs` unavailable;
  no LFS claim made.
- Archive notices were pushed to each source repository; final source heads are
  recorded as `archive_notice_sha` in `source-manifest.json`. GitHub API confirms
  `sims-backend`, `sims-frontend` and `sims-docs` are archived.
- Target `main` provider branch protection is unavailable on the current private
  GitHub plan. User approved governance control on 2026-07-28: short-lived
  feature branches, pull requests, applicable CI/QA evidence before merge,
  feature-branch cleanup after merge and direct `main` pushes only for approved
  migration or emergency changes with recorded evidence.
- `detect-secrets` findings reviewed: example database URLs, test keyword, local-only
  Compose placeholder and commit SHAs. No credential accepted as real.
- Independent migration/exclusion review: no remaining P0/P1 findings.

## Runtime and Build Evidence

- `docker compose config`: PASS.
- MySQL override config with test-only injected passwords: PASS.
- `docker compose build`: PASS for backend and frontend images.
- Compose smoke: backend healthy, `/health` returns 200, frontend `/` returns 200;
  services bind to loopback. Test containers, network and volumes removed afterward.
- Backend fresh SQLite `alembic upgrade head`: PASS through `0030_seva_area_perm`.
- Backend `pytest`: 26 passed with 276 inherited UTC deprecation warnings.
- Frontend `npx tsc --noEmit --incremental false`: PASS.
- Frontend `npm run build`: PASS.

## Inherited Source Debt

These results reproduce imported source state and were not introduced by subtree or
path relocation:

- Backend `ruff check .`: FAIL, 71 existing findings.
- Backend `mypy app`: FAIL, 133 existing findings.
- Frontend `npm run lint`: FAIL, 12 existing errors and 1 warning.
- Frontend has no unit-test script.
- `npm audit --omit=dev`: 13 advisories: 9 high, 3 moderate, 1 low.
- Frontend `/sign-in` returns 500 in explicit development-bypass mode because source
  omits `ClerkProvider`; root development app route passes.
- Unpushed backend/frontend local-auth work remains recovery-only in source worktrees
  after independent review found P0 authentication defects.

No application release, production readiness or zero-warning claim follows from this
migration PASS.
