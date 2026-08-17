# Retire skills and complete Sangat photo upload

Status: In progress
Owner: SIMS development

## Decision

Sevadar skills are retired. SIMS must not expose, validate, seed, import or
persist skill catalog or sevadar-skill data. Historical migrations remain as
archive evidence only. The retirement migration must not copy skill rows into
another structure.

Existing Sangat profile view already uses the approved headshot upload contract.
The Sangat edit form must expose the same crop-aware photo upload control so an
operator can update member details and photo from one form flow.

## Scope

### Skill retirement

- Remove `Skill` and `SevadarSkill` from SQLModel metadata and model exports.
- Remove skill response fields, request fields, validators, audit handling and
  `/api/v1/sevadars/skill-catalog`.
- Remove skill fixture seeding and skill rows from approved legacy configuration.
- Remove skill extraction from legacy configuration import.
- Preserve certificate and language migration behaviour.
- Replace the combined skill/certificate migration path with certificate-only
  support. Retired skill entrypoints fail closed instead of writing tables.
- Add retirement guard and a post-head Alembic migration that drops
  `sevadar_skill` before `skill`.
- Refuse migration when either table contains rows. Disposal must be explicit;
  silent data loss and silent migration are prohibited.
- Keep historical revisions and decision evidence immutable.

### Sangat photo upload

- Add `HeadshotEditor` to the Sangat edit form.
- Use existing `/api/v1/sangat/{sangat_id}/photo` endpoint and storage service.
- Keep JPEG/PNG/WEBP validation, mobile capture, 4:5 crop, server normalisation,
  replacement audit and cache invalidation unchanged.
- Expose an accessible upload trigger and preserve loading/error feedback.

## Acceptance

- No operational Python or TypeScript source references `Skill`, `SevadarSkill`,
  `skill_ids`, `skill-catalog`, `skill` or `sevadar_skill` outside explicitly
  marked historical evidence and retirement tests.
- Generated OpenAPI and TypeScript contracts contain no skill route or field.
- Fresh disposable migrations end with no `skill` or `sevadar_skill` tables.
- Non-empty retired skill tables make the cleanup migration fail with a clear
  reconciliation message.
- Stale skill payloads fail at the API boundary.
- Sangat edit form exposes `Change photo for <name>` and the crop dialog works
  with keyboard and mobile file capture.
- Existing profile-view upload and all certificate/language flows remain intact.

## Verification

- Backend: disposable SQLite migration run, contract verification, Ruff check,
  Ruff format check, mypy and full pytest with `PYTEST_FAIL_ON_SKIP=1`.
- Frontend: contract check, ESLint, TypeScript, Vitest, Prettier and production
  build.
- Runtime: Compose config/build and browser harness on desktop/mobile.
- Review: source scan for retired skill references, migration downgrade check,
  photo upload UI path and final diff review.

## Delivery

- Feature branch: `feat/retire-skills-photo-upload`.
- Atomic commit 1: skill retirement and contract/migration coverage.
- Atomic commit 2: Sangat edit-form photo upload and focused coverage.
- Push once after local gates pass. Merge through PR only after hosted checks and
  independent review pass. Delete local and remote feature branches after merge.

## Risks

- Existing environments with skill rows will stop at the cleanup migration until
  an operator explicitly disposes of those rows.
- The term “phontree” has no matching repository feature. This plan treats it as
  the requested Sangat photo upload option.
