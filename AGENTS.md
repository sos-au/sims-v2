# Agent Instructions

General conventions — Australian/British English, "must not look AI-generated", plan → implement → verify, Power-of-10 rules, 12 agent rules, maintenance philosophy — live in global guardrails (`~/dotfiles/ai/global-ai-guardrails.md`, auto-loaded by Claude Code and OpenCode). This file covers project-specific rules only.

Repository workflow: read `REPO_GOVERNANCE.md` before branch, commit, push, PR, merge or cleanup work.

For project context (architecture, models, known pitfalls), read `.memory-bank/PROJECT_CONTEXT.md`. For debugging history, read `.memory-bank/DEBUGGING_LOG.md`.

## Stack

Python/FastAPI backend + React frontend.

## Development Practices

- **Quality gates before commit and push:** ruff check and ruff format (Python), eslint and prettier (React). All must pass.
- **Build system:** uv + Hatchling. `pyproject.toml` + `uv.lock` + `Dockerfile` + CI must stay in sync. Any build system change must update all four in the same commit.
- **Docker:** Both backend and frontend containerised. `docker-compose.yml` is source of truth for local dev. Never rely on locally installed services not in Compose.
- **Testing:** Separate disposable SQLite test database via `.env.test`, loaded before the app factory. `pytest` for backend with mocked external API calls. Vitest (or equivalent) for React unit tests. Never run tests against the development database or generated `db.sqlite3`.

## Project-Specific Guardrails

Known failure modes in this stack:

1. **Validate at the API boundary.** Every FastAPI route must use a Pydantic request model. Never access `request.body()` raw or skip schema validation.
2. **Schema changes need full sweeps.** Any model change requires searching all routes, services, and React components for old attribute paths or stale type definitions.
3. **Test DB isolation is non-negotiable.** SQLite test configuration and `.env.test` must load before the app factory runs. Never let a test touch the development database or generated `db.sqlite3`.
4. **Build system consistency.** `pyproject.toml`, `uv.lock`, `Dockerfile`, and `.github/workflows/ci-cd.yml` must all agree on uv/Hatchling versions. Never change one without the others.
5. **Docker parity.** If a service (database, cache, queue) is needed locally, it must be in `docker-compose.yml`. No "works on my machine" workarounds.
6. **No direct external calls outside utility wrappers.** Third-party API calls go through dedicated utility or service modules. Never call external APIs inline inside route handlers.
7. **Frontend state is not a source of truth.** All authoritative data lives in the database. React state and caches are derived views. Never design a flow requiring the frontend to be the only holder of critical state.
