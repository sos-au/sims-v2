# SIMS operator upgrade guide

SIMS stores local data outside its replaceable package:

- Windows: `%LOCALAPPDATA%\SIMS`
- macOS: `~/Library/Application Support/SIMS`

This directory contains SQLite data, SQLite sidecar state and `media/`. Do not delete
or replace it when installing a new package.

## Before upgrade

1. Stop SIMS and confirm no `sims-backend` or Node process remains.
2. Run `backend/sims-backend --backup` and copy the verified archive to protected
   backup storage.
3. Record package version, source SHA and backup checksum.

## Upgrade

1. Install or unpack new package.
2. Start SIMS once. Startup creates a verified backup before applying migrations.
3. Confirm sign-in, current-centre data, one write operation and one media read.
4. Keep the backup until rollback retention expires.

## Rollback

1. Stop SIMS.
2. Reinstall previous package version.
3. Restore the last verified pre-upgrade backup only when forward compatibility fails.
4. Start SIMS and repeat smoke checks.

Never downgrade SQLite schema by deleting migration rows or by copying live database
files. Report migration or backup failure before using the application.

To restore a verified archive after stopping SIMS, run
`backend/sims-backend --restore /path/to/sims-backup-YYYYMMDDTHHMMSSZ.zip`.
