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

## v1 migration

`apps/backend/app/legacy_migration` is the only v1 to v2 migration tool. Run it from
`apps/backend` with `uv run python -m app.legacy_migration <command>`. It reads the v1
SQLite database and media folder, and never writes to either.

```bash
uv run python -m app.legacy_migration inspect --source-db V1_DB --source-media V1_MEDIA
uv run python -m app.legacy_migration snapshot --source-db V1_DB --source-media V1_MEDIA \
  --run-path RUN_DIR
uv run python -m app.legacy_migration rehearse --source-db V1_DB --source-media V1_MEDIA \
  --run-path RUN_DIR --database-centre CODE --application-revision REV \
  --destination-db NEW_DB [--decisions FILE] [--archive FILE] [--passphrase-file FILE]
uv run python -m app.legacy_migration report --run-path RUN_DIR
```

`rehearse` builds a fresh target database and writes the run evidence to `RUN_DIR`.
Resolve any questions the report raises in a decisions file and run `rehearse` again.
When the report is clean, `export --run-path RUN_DIR --output BUNDLE` seals the evidence.
`import --bundle BUNDLE --run-path RUN_DIR` verifies the sealed bundle and unpacks it into a
new run directory. It does not touch any database.
`compare` checks a source and a target database against each other. `publish-check` checks
an approval (`--run`, `--approve`, `--destination-db`, `--receipt`) without promoting.

Run the backfill right after the import and before anyone uses the app. It gives every
sevadar, sangat and family its human reference (SVD references keep the v1 number). The
command previews by default; add `--apply` to write:

```bash
uv run python -m app.cli backfill-identifiers --database-centre CODE [--apply]
```
