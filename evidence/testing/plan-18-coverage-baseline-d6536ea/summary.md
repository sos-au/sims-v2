# Plan 18 Package 5 Coverage Baseline

Target SHA: `d6536ea39b2b3c6536989383abd5e044716e2b59` (main before branch)
Branch: `quality/plan18-coverage-baseline`
Date: 2026-08-01

## Scope

- Pinned backend `pytest-cov` and Coverage.py tooling.
- Branch-enabled backend coverage with test files excluded from source totals.
- Pinned frontend Vitest V8 coverage for unit and component suites.
- Version-controlled initial floors and machine-readable XML/JSON/LCOV reports.

## First Red

- Backend coverage command failed before implementation because pytest did not
  recognise `--cov` options.
- Frontend coverage command failed before implementation because
  `@vitest/coverage-v8` was absent.

## Verification

- Backend coverage: PASS, 93 tests, 60.11% branch-enabled total; floor 60.00%.
- Frontend unit coverage: PASS, 100% statements/branches/functions/lines.
- Frontend component coverage: PASS, 40.76% statements, 19.54% branches,
  61.90% functions and 44.51% lines; floors 40/19/60/40.
- Backend Ruff, format and mypy: PASS.

## Residual Work

Mutation targets, survivor register, supply-chain scans, generated contract
authority and Package 6 release gates remain open under Plan 18.
