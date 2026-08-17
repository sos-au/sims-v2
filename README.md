# SIMS v2

SIMS v2 monorepo. Backend, frontend, public planning documents and future shared
API contracts now change under one Git history.

## Layout

```text
apps/backend/          FastAPI backend
apps/frontend/         Next.js frontend
docs/                  Public architecture, decisions, specs and plans
packages/api-contracts/ Shared generated contracts (planned)
scripts/               Repository-level tooling
```

## Local Development

```bash
docker compose up --build
```

- Frontend: <http://localhost:3000>
- Backend API: <http://localhost:8000>
- Health check: <http://localhost:8000/health>
- Demo sign-in: `demo.admin` / `local release passphrase 123`

Docker Compose injects backend environment variables directly and seeds reviewed
demo data on SQLite startup. It does not generate `apps/backend/.env`; create that
file from `apps/backend/.env.example` only for non-Compose local runs or local
overrides.

SQLite data stays in the `sqlite_data` Docker volume at `/app/.local/sims-dev.db`.
Compose removes retired skill rows from this approved development database before
running migration `0098`; other database profiles still fail closed and require
explicit disposal.
To use the optional MySQL profile, set `MYSQL_PASSWORD` and `MYSQL_ROOT_PASSWORD`
in an untracked root `.env`, then run:

```bash
docker compose -f docker-compose.yml -f docker-compose.mysql.yml up --build
```

Use this repository for all new changes. Source repositories supplied immutable
history only; no ongoing subtree synchronisation is supported.
