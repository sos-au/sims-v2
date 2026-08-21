# SIMS operator upgrade guide

SIMS stores local data outside its replaceable package:

- Windows: `%LOCALAPPDATA%\SIMS`
- macOS: `~/Library/Application Support/SIMS`

This directory contains SQLite data, SQLite sidecar state and `media/`. Do not delete
or replace it when installing a new package.

## Before upgrade

1. Run `stop-sims.cmd` on Windows or `./stop-sims.command` on macOS. The launcher
    stops both processes, checkpoints SQLite WAL data when active, and verifies database
    integrity. Do not delete SQLite `-wal`, `-shm` or `-journal` files manually.
2. Confirm no `sims-backend` or package Node process remains.
3. Run `backend/sims-backend --backup` and copy the verified archive to protected
   backup storage.
4. Record package version, source SHA and backup checksum.

## Upgrade

1. Install or unpack new package.
2. Run `start-sims.cmd` on Windows or `./start-sims.command` on macOS. It starts the
   backend and frontend, waits for health checks and opens the application.
3. Confirm sign-in, current-centre data, one write operation and one media read.
4. Keep the backup until rollback retention expires.

## Rollback

1. Stop SIMS.
2. Reinstall previous package version.
3. Restore the last verified pre-upgrade backup only when forward compatibility fails.
4. Start SIMS and repeat smoke checks.

Never downgrade SQLite schema by deleting migration rows or by copying live database
files. Report migration or backup failure before using the application.

## Troubleshooting logs

Backend and frontend logs stay outside replaceable package files:

- Windows: `%LOCALAPPDATA%\SIMS\logs\sims-backend.log` and `frontend.log`
- macOS: `~/Library/Application Support/SIMS/logs/sims-backend.log` and `frontend.log`

Copy both files when reporting a startup or migration failure. A package build also runs
all bundled migrations against a disposable SQLite database and fails before publishing
when that check does not reach Alembic head.

To restore a verified archive after stopping SIMS, run
`backend/sims-backend --restore /path/to/sims-backup-YYYYMMDDTHHMMSSZ.zip`.
