# Plan 18 Package 4 Browser Runtime Evidence

Target SHA: `e91848f3b595f301751e0294251b59e09a0e881f` (main before branch)
Branch: `test/plan-18-browser-runtime-harness`
Date: 2026-07-29

## Scope

- Add pinned Playwright browser harness and axe accessibility check.
- Boot the reviewed migrated/seeded Compose runtime with an isolated project name,
  ports and SQLite volume.
- Probe backend health, public sign-in load, frontend/backend connectivity and the
  authenticated application shell on desktop and mobile Chromium.
- Upload bounded browser artefacts from CI and keep local artefacts out of lint,
  format and Docker build contexts.

## First Red

- Baseline state: no `test:e2e:harness` script or Playwright config existed.
- First executable harness run: `npx npm@12.0.1 run test:e2e:harness` failed after
  booting Compose because the shell test assumed Melbourne while the live API selected
  Darwin Satellite. The assertion now accepts any centre returned by `/api/v1/centres`.
- Second executable red: the same command failed on axe `color-contrast` violations in
  dashboard content. The fix darkened `--ink-mute` and `--ink-faint` tokens.

## Verification

- `npx npm@12.0.1 ci`: PASS; local Node was v26.5.0, so npm reported the
  expected engine warning while CI remains pinned to Node 24.15.0.
- `npx npm@12.0.1 run test:e2e:harness:install`: PASS after retry with a longer
  timeout; Chromium installed under ignored `.cache/ms-playwright`.
- `npx npm@12.0.1 run test:e2e:harness`: PASS, 6 tests across desktop and mobile
  Chromium, 0 failures, 0 skips.
- Compose cleanup probes after the harness: no `simsv2e2e*` containers or volumes.
- `npx npm@12.0.1 test`: PASS, 2 Vitest tests.
- `npx npm@12.0.1 run lint`: PASS.
- `npx npm@12.0.1 run typecheck`: PASS.
- `npx npm@12.0.1 run format`: PASS.
- `npx npm@12.0.1 run build`: PASS.
- `npx npm@12.0.1 audit --audit-level=high --json`: PASS, 0 high/critical.
- `npx npm@12.0.1 audit --omit=dev --audit-level=high --json`: PASS, 0 high/critical.
- `python scripts/validate_docs.py docs`: PASS.
- `docker compose config --quiet`: PASS.
- `docker compose build`: PASS.
- `git diff --check`: PASS.

## Boundaries

- No auth, logout, denial, centre-scope or domain workflow scenarios were added.
- The harness uses the reviewed demo credentials only to establish a real cookie-backed
  session for generic shell loading.
- Plan 16 and owner domain plans still own sign-in, logout, privileged assurance,
  denial and centre-scoped browser acceptance evidence.
