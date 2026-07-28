# Decision 007: Python 3.14 and uv Runtime

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Platform, Security, QA

## Decision Requested

Move backend dependency/build management from Poetry to pinned uv with Hatchling,
and move supported Python runtime to 3.14 before further schema expansion.

## Proposed Direction

- Record exact approved Python 3.14 patch, uv version, Node/npm version and
  Hatchling/build-tool versions in baseline matrix before lock generation. Apply
  those exact pins in `.python-version`, project metadata, Docker and CI; floating
  `3.14.x` selectors are not reproducible baselines.
- Assert every selected installer/action/image/tool version in CI before any
  lockfile command runs.
- Use `pyproject.toml` plus committed `uv.lock`.
- Use Hatchling as build backend unless a documented alternative is accepted.
- Use `uv sync --locked`, `uv run --locked` and `uv build` in local/CI/Docker;
  build-system requirements are exact and hash-verified through the approved
  build-constraint/provenance process because `uv.lock` alone does not make the
  build environment reproducible.
- Commit hashed build constraints and provenance/SBOM evidence; verify a clean
  target environment with the approved constrained install followed by `uv build`.
- Complete Decision 023's stable dependency/security baseline review before
  generating or accepting `uv.lock`; uv/tool versions are not locked first.
- Update `AGENTS.md`, Dockerfile, Compose, CI and docs atomically.
- Use native `uuid.uuid7()` behind one project helper; database stores UUIDs
  according to the approved portability strategy.

## Risks and Gates

- Verify FastAPI, SQLModel, SQLAlchemy, Pillow, database drivers and test tools
  against Python 3.14.
- Verify all direct/transitive runtime and development packages against supported
  release lines, advisory databases, licences and compatibility constraints.
- Rebuild lockfile from clean environment, not by copying Poetry resolution.
- Generate the final `uv.lock` first, then rerun advisory, licence, SBOM and image
  scans against that exact lock and immutable image digest; record lock hash,
  image digest and target platform tuple before approval. Poetry-export results
  cannot substitute for this final uv-lock audit.
- Run full migration, tests, lint, type and Docker gates before feature work.
- Do not accept a baseline with unreviewed critical/high advisories or expired
  dependency exceptions.
- Do not claim UUIDv7 analytics benefit until indexes/query plans are measured.

## Accepted Baseline

- Python: `3.14.6` in `.python-version`, backend `.python-version`, Docker and CI.
- uv: `0.11.32` in backend Docker and CI assertion.
- Build backend: `hatchling==1.31.0`.
- Backend lock authority: `apps/backend/uv.lock`; Poetry lock removed.
- Runtime commands: `uv sync --locked`, `uv run --locked`, `uv build`.
