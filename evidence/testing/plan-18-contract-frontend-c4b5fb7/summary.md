# Plan 18 Package 3 Contract and Frontend Evidence

Target SHA: `c4b5fb7d17da522fdfffea8ce6de49c08800fbd4` (main before branch)
Branch: `test/plan-18-contract-frontend`
Date: 2026-07-29

## Scope

- Deterministic OpenAPI export and drift verification.
- Generated API contract artefacts in `packages/api-contracts/`.
- Frontend Vitest unit and jsdom component test commands.
- Minimal Testing Library component/accessibility-semantic check.

## First Red

- Command: `uv run --project apps/backend --locked python scripts/verify_api_contract.py`
- Baseline result before generation: missing generated contract artefacts.
- Command: `npm run test:component`
- Baseline result before configuration: missing component test script.

## Verification

- `uv run --project apps/backend --locked python scripts/verify_api_contract.py`: PASS.
- `npm run test`: PASS, 2 tests across unit and component suites.
- `npm run lint`: PASS.
- `npm run typecheck`: PASS.
- `npm run format`: PASS.
- `python scripts/validate_docs.py docs`: PASS.
- `git diff --check`: PASS.

## Boundaries

- No backend API semantics changed.
- Existing handwritten frontend API types remain until a later package migrates callers
  to generated contract-aware types.
