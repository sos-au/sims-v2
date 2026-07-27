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

Private analysis, local databases, uploads and generated runtime files are not part
of this repository.

## Local Development

```bash
docker compose up --build
```

- Frontend: <http://localhost:3000>
- Backend API: <http://localhost:8000>
- Health check: <http://localhost:8000/health>

SQLite data stays in the `sqlite_data` Docker volume. To use the optional MySQL
profile, set `MYSQL_PASSWORD` and `MYSQL_ROOT_PASSWORD` in an untracked root `.env`,
then run:

```bash
docker compose -f docker-compose.yml -f docker-compose.mysql.yml up --build
```

Use this repository for all new changes. Source repositories supplied immutable
history only; no ongoing subtree synchronisation is supported.
