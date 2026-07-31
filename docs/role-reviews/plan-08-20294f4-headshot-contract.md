# Plan 8 Headshot Contract QA

Target SHA: `20294f4`
QA disposition: `PASS` for headshot normalisation slice; `FAIL` for Plan 8 overall
Plan disposition: remain in `docs/exec-plans/active/`

## Scope

Reviewed Decision 010/011 ratification, Spec 18 dimensions, new-upload
normalisation, EXIF handling, minimum source bounds, malformed input handling and
regression coverage.

## Validation

- Backend full suite, headshot regression tests, Ruff, format and mypy: PASS.
- Frontend lint, typecheck, tests, format and production build: PASS.
- API contract, documentation, Compose configuration and backend Docker build: PASS.
- Independent code review of the corrected target: no remaining findings.

## Findings

- `P1` `apps/backend/docs/features/file-storage.md:55-62`: operator crop
  coordinates and crop UI are not yet implemented; current endpoint uses a
  documented deterministic centre-crop fallback.
- `P1` `apps/backend/docs/features/file-storage.md:62-65`: existing stored
  photos may retain legacy dimensions; bounded backfill/version gating is required
  before canonical card use.
- `P1` `docs/exec-plans/active/08-media-documents-reporting-runtime.md:76-113`:
  media variants, placeholder approval, card batches, BADGY export, documents,
  reports and runtime evidence remain unimplemented.

## Decision

The fixed `800x1000` RGB JPEG contract is deterministic and guarded. Do not move
Plan 8 to `completed/` until crop, derivative/backfill, card, document and report
packages pass their acceptance gates.
