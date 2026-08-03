# Plan 18 Current Target Core Validation

Target SHA: `eff5d18fb3c7fedfc537f02da12e95845184ad65` (main)
Recorded: 2026-08-02
Workflow: [Application CI run 30703279222](https://github.com/sos-au/sims-v2/actions/runs/30703279222)
Disposition: core CI PASS; final independent QA remains open

## Immutable Run

The push-to-main workflow ran against target SHA `eff5d18` with all jobs
successful:

- Backend: disposable test-database verification, lint, format, mypy, tests
  with coverage, seeded QA database build, fixture packaging and fixture
  verification.
- Frontend: pinned npm install, production and development dependency audits,
  lint, typecheck, unit/component tests, coverage, format and build.
- Browser runtime: Chromium install and desktop/mobile migrated Compose harness
  with artefact upload.
- Repository: documentation validation, Compose configuration and image build.

## Local Validation

- `uv run python scripts/validate_docs.py docs`: PASS.
- `git diff --check`: PASS.
- No application, dependency or workflow changes were introduced by this
  evidence record.

## Linked Evidence

- Coverage baseline: `evidence/testing/plan-18-coverage-baseline-d6536ea/`.
- Mutation compatibility failures:
  `evidence/testing/plan-18-mutation-pilot-233ce8d/` and
  `evidence/testing/plan-18-mutation-pilot-a0632a5/`.
- Browser foundation: `evidence/testing/plan-18-browser-runtime-e91848f/`.
- Contract/frontend foundation:
  `evidence/testing/plan-18-contract-frontend-c4b5fb7/`.

## Residual Risk

This record does not close Plan 18. Coverage ratchet approval, mutation score,
full supply-chain scanning, generated contract authority, aggregate/scheduled/
release gates and independent final QA remain incomplete. Frontend npm audit
success does not replace required backend export, pip-audit, OSV, Trivy, SBOM,
licence and exception-register gates.
