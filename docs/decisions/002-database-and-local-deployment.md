# Decision 002: Database and Local Deployment Profiles

Status: Accepted
Implementation evidence: Pending
Approval evidence: User ratified Decision 002 on 2026-08-01; legacy accepted defaults remain in force pending implementation evidence.
Date: 2026-07-26
Owner: Lead developer
Approvers: Architecture, Platform, QA

## Decision Requested

Keep database abstraction only where each claimed engine have migration, query, runtime evidence. Local laptop operation = supported product profile, not side effect of SQLite model tests.

## Decision

- Docker Compose = source of truth for local services.
- SQLite = single-writer local profile only after fresh/upgrade migration,
  foreign-key/startup enforcement, bounded lock/busy-timeout, backup/restore,
  crash-recovery and workflow smoke tests pass. Any failed constraint needs accepted
  mitigation or profile stays unsupported.
- MySQL stays hosted-only profile only if exact server/config target passes full
  migration, integration, constraint, backup/restore and route suite.
- PostgreSQL not current profile; future add need separate decision + test plan.
- Storage, auth, job adapters need local impls for offline-capable profile.

## Meaning in Practice

- `docker-compose.yml` define supported local service names, images, versions, networks, health checks, env wiring, volumes, startup deps. Local dev and CI smoke flows use those, not undocumented laptop services.
- SQLite = file in local single-writer profile, not database container. Compose still define frontend, backend, required local supporting services around that file.
- Packaged non-Docker laptop bundle = separate supported profile. Must reproduce same service/config contract.
- MySQL not default local database. Hosted compatibility profile only after real-MySQL migration, integration, backup/restore, route tests pass. Gates fail → MySQL not advertised supported just because SQLModel can create tables.

## Required Gates

- Fresh migration + rollback evidence per supported engine.
- Raw SQL and enum/datetime dialect audit.
- Two-centre seed data + workflow smoke tests.
- Backup/export + restore rehearsal for local data.
- Single-writer lock/timeout guidance for SQLite.
- No production claim from in-memory test databases.

## Test Engine Contract

Project test engine = disposable SQLite. Test config must load before app import, reject dev database URL, run Alembic migrations from empty file, delete file after test run. In-memory `create_all` fixtures may stay for narrow unit tests, but they not satisfy migration evidence.

MySQL = optional hosted compatibility profile. Need separate migration, integration, backup/restore evidence before release claims. PostgreSQL not part of current deployment or test contract.
