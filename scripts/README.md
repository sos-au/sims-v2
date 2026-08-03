# Repository Scripts

Repository-level validation, contract generation, packaging and release scripts live
here. Application-specific scripts remain under their owning app.

## Schema references

Run `python scripts/validate_schema_refs.py` from repository root to check literal
runtime SQL table references against SQLModel `__tablename__` declarations. Migration
scripts and tests are excluded because migration scripts intentionally reference legacy
source schemas. Use `--json` for machine-readable findings.
