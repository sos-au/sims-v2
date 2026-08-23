"""Repair temporal role history and add forward-only interval guards."""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.base import new_uuid

revision = "0113_role_history_integrity"
down_revision = "0112_role_owner_centre_integrity"
branch_labels = None
depends_on = None


def _assignment_end(row: dict) -> object | None:
    ends = [value for value in (row["expires_at"], row["revoked_at"]) if value is not None]
    return min(ends) if ends else None


def _serialise_datetime(value: object | None) -> str | None:
    if value is None:
        return None
    isoformat = getattr(value, "isoformat", None)
    return isoformat() if callable(isoformat) else str(value)


def _audit_table():
    return sa.table(
        "audit_log",
        sa.column("id", sa.String()),
        sa.column("created_by", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("entity_type", sa.String()),
        sa.column("entity_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("action", sa.String()),
        sa.column("event_class", sa.String()),
        sa.column("source", sa.String()),
        sa.column("schema_version", sa.Integer()),
        sa.column("field", sa.String()),
        sa.column("old_value", sa.String()),
        sa.column("new_value", sa.String()),
        sa.column("reason", sa.String()),
        sa.column("redaction_policy", sa.String()),
    )


def _consolidate_overlaps(bind) -> None:
    assignments = sa.table(
        "user_centre_role",
        sa.column("id", sa.String()),
        sa.column("user_id", sa.String()),
        sa.column("role_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("valid_from", sa.DateTime(timezone=True)),
        sa.column("expires_at", sa.DateTime(timezone=True)),
        sa.column("revoked_at", sa.DateTime(timezone=True)),
    )
    audit = _audit_table()
    rows = bind.execute(
        sa.select(assignments).order_by(
            assignments.c.user_id,
            assignments.c.role_id,
            assignments.c.centre_id,
            assignments.c.valid_from,
            assignments.c.id,
        )
    ).mappings()
    current_key: tuple[str, str, str | None] | None = None
    current_end: object | None = None
    for row in rows:
        candidate = dict(row)
        key = (candidate["user_id"], candidate["role_id"], candidate["centre_id"])
        if key != current_key:
            current_key = key
            current_end = _assignment_end(candidate)
            continue
        candidate_end = _assignment_end(candidate)
        if current_end is not None and candidate["valid_from"] >= current_end:
            current_end = candidate_end
            continue
        if current_end is None or (candidate_end is not None and candidate_end <= current_end):
            now = utc_now()
            bind.execute(
                sa.update(assignments)
                .where(assignments.c.id == candidate["id"])
                .values(
                    revoked_at=candidate["valid_from"],
                    updated_by="system",
                    updated_at=now,
                )
            )
            bind.execute(
                sa.insert(audit).values(
                    id=new_uuid(),
                    created_by="system",
                    created_at=now,
                    updated_by="system",
                    updated_at=now,
                    entity_type="user",
                    entity_id=candidate["user_id"],
                    centre_id=candidate["centre_id"],
                    action="user.role_revoke.system",
                    event_class="SYSTEM_IMPORT",
                    source="SYSTEM",
                    schema_version=1,
                    field="role_assignment",
                    old_value=json.dumps(
                        {
                            "assignment_id": candidate["id"],
                            "role_id": candidate["role_id"],
                            "centre_id": candidate["centre_id"],
                            "valid_from": _serialise_datetime(candidate["valid_from"]),
                            "expires_at": _serialise_datetime(candidate["expires_at"]),
                            "revoked_at": _serialise_datetime(candidate["revoked_at"]),
                        },
                        sort_keys=True,
                    ),
                    new_value=json.dumps(
                        {
                            "decision": "reconciled_overlap",
                            "valid_from": _serialise_datetime(candidate["valid_from"]),
                            "expires_at": _serialise_datetime(candidate["expires_at"]),
                            "revoked_at": _serialise_datetime(candidate["valid_from"]),
                        },
                        sort_keys=True,
                    ),
                    reason="Temporal role history migration reconciliation.",
                    redaction_policy="security-v2",
                )
            )
            continue
        old_valid_from = candidate["valid_from"]
        now = utc_now()
        bind.execute(
            sa.update(assignments)
            .where(assignments.c.id == candidate["id"])
            .values(valid_from=current_end, updated_by="system", updated_at=now)
        )
        bind.execute(
            sa.insert(audit).values(
                id=new_uuid(),
                created_by="system",
                created_at=now,
                updated_by="system",
                updated_at=now,
                entity_type="user",
                entity_id=candidate["user_id"],
                centre_id=candidate["centre_id"],
                action="user.role_revoke.system",
                event_class="SYSTEM_IMPORT",
                source="SYSTEM",
                schema_version=1,
                field="valid_from",
                old_value=json.dumps(
                    {
                        "assignment_id": candidate["id"],
                        "valid_from": _serialise_datetime(old_valid_from),
                        "expires_at": _serialise_datetime(candidate["expires_at"]),
                        "revoked_at": _serialise_datetime(candidate["revoked_at"]),
                    },
                    sort_keys=True,
                ),
                new_value=json.dumps(
                    {
                        "decision": "shifted_overlap",
                        "valid_from": _serialise_datetime(current_end),
                        "expires_at": _serialise_datetime(candidate["expires_at"]),
                        "revoked_at": _serialise_datetime(candidate["revoked_at"]),
                    },
                    sort_keys=True,
                ),
                reason="Temporal role history migration reconciliation.",
                redaction_policy="security-v2",
            )
        )
        current_end = candidate_end


def _drop_sqlite_guards() -> None:
    for name in (
        "trg_role_expiry_insert",
        "trg_role_expiry_update",
        "trg_role_interval_insert",
        "trg_role_interval_update",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {name}")


def _restore_sqlite_guards() -> None:
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_expiry_insert
        BEFORE INSERT ON user_centre_role
        WHEN NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from
        BEGIN SELECT RAISE(ABORT, 'expires_at must be later than valid_from'); END
        """
    )

    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_expiry_update
        BEFORE UPDATE OF valid_from, expires_at ON user_centre_role
        WHEN NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from
        BEGIN SELECT RAISE(ABORT, 'expires_at must be later than valid_from'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_interval_insert
        BEFORE INSERT ON user_centre_role
        WHEN EXISTS (
          SELECT 1 FROM user_centre_role old
          WHERE old.user_id = NEW.user_id AND old.role_id = NEW.role_id
          AND (old.centre_id = NEW.centre_id OR (old.centre_id IS NULL AND NEW.centre_id IS NULL))
          AND (NEW.revoked_at IS NULL OR NEW.valid_from < NEW.revoked_at)
          AND (old.revoked_at IS NULL OR old.valid_from < old.revoked_at)
          AND (NEW.expires_at IS NULL OR old.valid_from < NEW.expires_at)
          AND (NEW.revoked_at IS NULL OR old.valid_from < NEW.revoked_at)
          AND (old.expires_at IS NULL OR NEW.valid_from < old.expires_at)
          AND (old.revoked_at IS NULL OR NEW.valid_from < old.revoked_at)
        )
        BEGIN SELECT RAISE(ABORT, 'overlapping role assignment'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_interval_update
        BEFORE UPDATE OF user_id, role_id, centre_id, valid_from, expires_at, revoked_at
        ON user_centre_role
        WHEN EXISTS (
          SELECT 1 FROM user_centre_role old
          WHERE old.id != NEW.id AND old.user_id = NEW.user_id AND old.role_id = NEW.role_id
          AND (old.centre_id = NEW.centre_id OR (old.centre_id IS NULL AND NEW.centre_id IS NULL))
          AND (NEW.revoked_at IS NULL OR NEW.valid_from < NEW.revoked_at)
          AND (old.revoked_at IS NULL OR old.valid_from < old.revoked_at)
          AND (NEW.expires_at IS NULL OR old.valid_from < NEW.expires_at)
          AND (NEW.revoked_at IS NULL OR old.valid_from < NEW.revoked_at)
          AND (old.expires_at IS NULL OR NEW.valid_from < old.expires_at)
          AND (old.revoked_at IS NULL OR NEW.valid_from < old.revoked_at)
        )
        BEGIN SELECT RAISE(ABORT, 'overlapping role assignment'); END
        """
    )


def _restore_sqlite_expiry_guards() -> None:
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_expiry_insert
        BEFORE INSERT ON user_centre_role
        WHEN NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from
        BEGIN SELECT RAISE(ABORT, 'expires_at must be later than valid_from'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_expiry_update
        BEFORE UPDATE OF valid_from, expires_at ON user_centre_role
        WHEN NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from
        BEGIN SELECT RAISE(ABORT, 'expires_at must be later than valid_from'); END
        """
    )


def _restore_postgresql_guards() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION sims_role_assignment_interval_guard()
        RETURNS trigger LANGUAGE plpgsql AS $guard$
        DECLARE new_end timestamp;
        BEGIN
          PERFORM pg_advisory_xact_lock(hashtext(
            NEW.user_id || ':' || NEW.role_id || ':' || COALESCE(NEW.centre_id, '')
          ));
          IF NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from THEN
            RAISE EXCEPTION 'expires_at must be later than valid_from';
          END IF;
          new_end := LEAST(COALESCE(NEW.expires_at, TIMESTAMP '9999-12-31'),
                           COALESCE(NEW.revoked_at, TIMESTAMP '9999-12-31'));
          IF NEW.valid_from < new_end AND EXISTS (
            SELECT 1 FROM user_centre_role old
            WHERE old.id <> NEW.id AND old.user_id = NEW.user_id
            AND old.role_id = NEW.role_id
            AND old.centre_id IS NOT DISTINCT FROM NEW.centre_id
            AND (old.revoked_at IS NULL OR old.valid_from < old.revoked_at)
            AND (old.expires_at IS NULL OR old.valid_from < old.expires_at)
            AND old.valid_from < new_end
            AND NEW.valid_from < LEAST(COALESCE(old.expires_at, TIMESTAMP '9999-12-31'),
                                       COALESCE(old.revoked_at, TIMESTAMP '9999-12-31'))
          ) THEN
            RAISE EXCEPTION 'overlapping role assignment';
          END IF;
          RETURN NEW;
        END;
        $guard$;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_interval_guard ON user_centre_role")
    op.execute(
        """
        CREATE TRIGGER trg_role_assignment_interval_guard
        BEFORE INSERT OR UPDATE OF user_id, role_id, centre_id, valid_from, expires_at, revoked_at
        ON user_centre_role FOR EACH ROW
        EXECUTE FUNCTION sims_role_assignment_interval_guard()
        """
    )


def _restore_mysql_guards() -> None:
    for suffix, operation, predicate in (
        ("insert", "INSERT", ""),
        ("update", "UPDATE", "AND old.id <> NEW.id"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS trg_role_interval_{suffix}")
        op.execute(
            f"""
            CREATE TRIGGER trg_role_interval_{suffix}
            BEFORE {operation} ON user_centre_role FOR EACH ROW
            BEGIN
              DECLARE role_guard VARCHAR(36);
              SELECT id INTO role_guard FROM role WHERE id = NEW.role_id FOR UPDATE;
              IF NEW.expires_at IS NOT NULL AND NEW.expires_at <= NEW.valid_from THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT =
                  'expires_at must be later than valid_from';
              END IF;
              IF EXISTS (
                SELECT 1 FROM user_centre_role old
                WHERE old.user_id = NEW.user_id AND old.role_id = NEW.role_id
                AND (old.centre_id <=> NEW.centre_id) {predicate}
                AND (NEW.revoked_at IS NULL OR NEW.valid_from < NEW.revoked_at)
                AND (old.revoked_at IS NULL OR old.valid_from < old.revoked_at)
                AND (NEW.expires_at IS NULL OR old.valid_from < NEW.expires_at)
                AND (NEW.revoked_at IS NULL OR old.valid_from < NEW.revoked_at)
                AND (old.expires_at IS NULL OR NEW.valid_from < old.expires_at)
                AND (old.revoked_at IS NULL OR NEW.valid_from < old.revoked_at)
              ) THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'overlapping role assignment';
              END IF;
            END
            """
        )


def upgrade() -> None:
    bind = op.get_bind()
    assignments = sa.table(
        "user_centre_role",
        sa.column("id", sa.String()),
        sa.column("user_id", sa.String()),
        sa.column("role_id", sa.String()),
        sa.column("centre_id", sa.String()),
        sa.column("valid_from", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    sqlite_repair_rows: list[dict[str, object]] = []
    sqlite_repair_at = utc_now()
    if bind.dialect.name == "sqlite":
        sqlite_repair_rows = (
            bind.execute(
                sa.select(
                    assignments.c.id,
                    assignments.c.user_id,
                    assignments.c.role_id,
                    assignments.c.centre_id,
                    assignments.c.valid_from,
                ).where(
                    sa.or_(
                        assignments.c.valid_from.is_(None),
                        assignments.c.valid_from == "1970-01-01 00:00:00",
                    )
                )
            )
            .mappings()
            .all()
        )
        bind.execute(
            sa.update(assignments)
            .where(
                sa.or_(
                    assignments.c.valid_from.is_(None),
                    assignments.c.valid_from == "1970-01-01 00:00:00",
                )
            )
            .values(valid_from=sqlite_repair_at, updated_by="system", updated_at=sqlite_repair_at)
        )
    roles = sa.table(
        "role",
        sa.column("id", sa.String()),
        sa.column("is_national", sa.Boolean()),
    )
    audit = _audit_table()
    for row in sqlite_repair_rows:
        bind.execute(
            sa.insert(audit).values(
                id=new_uuid(),
                created_by="system",
                created_at=utc_now(),
                updated_by="system",
                updated_at=utc_now(),
                entity_type="user",
                entity_id=row["user_id"],
                centre_id=row["centre_id"],
                action="user.role_revoke.system",
                event_class="SYSTEM_IMPORT",
                source="SYSTEM",
                schema_version=1,
                field="valid_from",
                old_value=json.dumps(
                    {
                        "assignment_id": row["id"],
                        "valid_from": _serialise_datetime(row["valid_from"]),
                    },
                    sort_keys=True,
                ),
                new_value=json.dumps(
                    {
                        "assignment_id": row["id"],
                        "valid_from": _serialise_datetime(sqlite_repair_at),
                    },
                    sort_keys=True,
                ),
                reason="SQLite temporal role history migration reconciliation.",
                redaction_policy="security-v2",
            )
        )
    national_scope_rows = (
        bind.execute(
            sa.select(
                assignments.c.id,
                assignments.c.user_id,
                assignments.c.role_id,
                assignments.c.centre_id,
            )
            .join(roles, roles.c.id == assignments.c.role_id)
            .where(roles.c.is_national == sa.true(), assignments.c.centre_id.is_not(None))
        )
        .mappings()
        .all()
    )
    now = utc_now()
    national_assignment_ids = (
        sa.select(assignments.c.id)
        .join(roles, roles.c.id == assignments.c.role_id)
        .where(roles.c.is_national == sa.true())
    )
    bind.execute(
        sa.update(assignments)
        .where(assignments.c.id.in_(national_assignment_ids))
        .values(centre_id=None, updated_by="system", updated_at=now)
    )
    for row in national_scope_rows:
        now = utc_now()
        bind.execute(
            sa.insert(audit).values(
                id=new_uuid(),
                created_by="system",
                created_at=now,
                updated_by="system",
                updated_at=now,
                entity_type="user",
                entity_id=row["user_id"],
                centre_id=row["centre_id"],
                action="user.role_revoke.system",
                event_class="SYSTEM_IMPORT",
                source="SYSTEM",
                schema_version=1,
                field="centre_id",
                old_value=json.dumps(
                    {"assignment_id": row["id"], "centre_id": row["centre_id"]},
                    sort_keys=True,
                ),
                new_value=json.dumps(
                    {"decision": "national_scope_normalized", "centre_id": None},
                    sort_keys=True,
                ),
                reason="National role assignment scope migration reconciliation.",
                redaction_policy="security-v2",
            )
        )
    _consolidate_overlaps(bind)
    invalid = bind.execute(
        sa.text(
            "SELECT 1 FROM user_centre_role "
            "WHERE expires_at IS NOT NULL AND expires_at <= valid_from LIMIT 1"
        )
    ).first()
    if invalid is not None:
        raise RuntimeError("Cannot add temporal guards with invalid expiry intervals.")
    if bind.dialect.name == "sqlite":
        _drop_sqlite_guards()
        _restore_sqlite_expiry_guards()
        _restore_sqlite_guards()
    elif bind.dialect.name == "postgresql":
        _restore_postgresql_guards()
    elif bind.dialect.name == "mysql":
        _restore_mysql_guards()
    else:
        raise RuntimeError(f"Unsupported database dialect: {bind.dialect.name}")
    if not any(
        index["name"] == "ix_user_centre_role_temporal"
        for index in sa.inspect(bind).get_indexes("user_centre_role")
    ):
        op.create_index(
            "ix_user_centre_role_temporal",
            "user_centre_role",
            ["user_id", "role_id", "centre_id", "valid_from"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if any(
        index["name"] == "ix_user_centre_role_temporal"
        for index in sa.inspect(bind).get_indexes("user_centre_role")
    ):
        op.drop_index("ix_user_centre_role_temporal", table_name="user_centre_role")
    if bind.dialect.name == "sqlite":
        _drop_sqlite_guards()
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_role_assignment_interval_guard ON user_centre_role")
        op.execute("DROP FUNCTION IF EXISTS sims_role_assignment_interval_guard()")
    elif bind.dialect.name == "mysql":
        op.execute("DROP TRIGGER IF EXISTS trg_role_interval_insert")
        op.execute("DROP TRIGGER IF EXISTS trg_role_interval_update")
