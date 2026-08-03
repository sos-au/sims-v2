# Repository Scripts

Repository-level validation, contract generation, packaging and release scripts live
here. Application-specific scripts remain under their owning app.

## Schema references

Run `python scripts/validate_schema_refs.py` from repository root to check literal
runtime SQL table references against SQLModel `__tablename__` declarations. Migration
scripts and tests are excluded because migration scripts intentionally reference legacy
source schemas. Use `--json` for machine-readable findings.

## SQLite reconciliation evidence

Run this exact safe command from repository root for a disposable SQLite database:

```sh
python scripts/reconcile_sqlite.py --database /path/to/reconciliation.db --output /path/to/reconciliation.json
```

The script opens only SQLite databases in read-only mode, refuses basename `db.sqlite3`
case-insensitively, writes output atomically, and fails when its bounded row limit or
schema checks prevent reliable evidence. It reports SQLite counts, deterministic row
checksums, Alembic revisions and foreign-key orphan counts. This is SQLite evidence
only. It makes no MySQL claim and does not complete Plan 12.
