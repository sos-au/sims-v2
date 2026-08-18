# Retire skills and implement household phone-tree files

Status: Completed
Owner: SIMS development
Approvers: Product, Security, Privacy, Operations, QA
Date: 2026-08-17
Completion evidence: PR #145 merged at `a20d37d`; final seed, migration,
contract, backend, frontend and browser validation completed on current main.

## Decision

Sevadar skills are retired. SIMS must not expose, validate, seed, import or
persist skill catalog or sevadar-skill data. Historical migrations remain as
archive evidence only. The retirement migration must not copy skill rows into
another structure.

Profile photos belong to Sevadars only. Sangat creation, edit and profile screens
must not offer photo capture or upload. Sevadar owns profile-photo storage, while
Sangat consumers resolve linked Sevadar photos.
Families require one current protected phone-tree form with replacement and
removal history.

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

### Sevadar photo upload

- Remove Sangat photo controls and `/api/v1/sangat/{sangat_id}/photo` writes.
- Use `/api/v1/sevadars/{sevadar_id}/photo` for Sevadar photo writes.
- Keep JPEG/PNG/WEBP validation, mobile capture, 4:5 crop, server normalisation,
  replacement audit and cache invalidation unchanged.
- Store Sevadar profile ownership in `sevadar.photo_file_id`; Sangat records only
  expose the linked Sevadar photo.

### Household phone-tree form

- Store one current `phone_tree_file_id` on `family`.
- Add protected family-scoped upload, replace and delete routes.
- Reuse document validation, storage, centre scope, audit and soft-delete behaviour.
- Expose upload during Sangat creation, edit and profile flows.

## Acceptance

- No operational Python or TypeScript source references `Skill`, `SevadarSkill`,
  `skill_ids`, `skill-catalog`, `skill` or `sevadar_skill` outside explicitly
  marked historical evidence and retirement tests.
- Generated OpenAPI and TypeScript contracts contain no skill route or field.
- Fresh disposable migrations end with no `skill` or `sevadar_skill` tables.
- Non-empty retired skill tables make the cleanup migration fail with a clear
  reconciliation message.
- Stale skill payloads fail at the API boundary.
- Sangat screens expose no photo write control.
- Sevadar profile exposes `Change photo for <name>` and the crop dialog works
  with keyboard and mobile file capture.
- Household phone-tree upload, replacement, protected download and removal work
  from the Sangat flows.
- Existing profile-view upload and all certificate/language flows remain intact.

## Progress

- [x] Skills removed from operational models, APIs, fixtures, imports and contracts.
- [x] Retirement migration and explicit local-development disposal guard shipped.
- [x] Sangat photo writes removed; Sevadar photo ownership and linked projection shipped.
- [x] Family phone-tree upload, replacement, protected read and removal shipped.
- [x] Reference seed data contains no retired skill table entries.
- [x] Independent review, full rerun and handoff evidence complete.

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
- Atomic commit 2: Sevadar photo boundary and household phone-tree files.
- Push once after local gates pass. Merge through PR only after hosted checks and
  independent review pass. Delete local and remote feature branches after merge.

## Final Evidence

- PR #145 merged skill retirement, Sevadar photo ownership and phone-tree runtime.
- Alembic revisions `0098_retire_skills`, `0099_family_phone_tree`,
  `0100_retire_non_sevadar_photos` and `0101_sevadar_photo_pointer` are applied
  and covered by migration tests.
- `test_skill_retirement.py`, `test_member_photo_phone_tree.py` and certificate
  migration tests pass; source scan rejects operational skill writers.
- `apps/backend/fixtures/reference/legacy_configuration.json` contains no skill
  seed or excluded-table entries. Historical migration revisions remain archive
  evidence only.
- Main baseline and current feature branch full backend, frontend, Compose and
  browser validation passed.
- Residual risk: existing local databases with skill rows still require explicit
  `APP_ENV=development` disposal before cleanup migration.

## Risks

- Existing environments with skill rows will stop at the cleanup migration until
  an operator explicitly disposes of those rows.
- Phone-tree forms are family documents, not Sangat profile photos.
