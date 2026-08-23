"""Allow non-overlapping role assignment history for one user."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0111_temporal_role_assignments"
down_revision = "0110_custom_role_metadata"
branch_labels = None
depends_on = None


def _restore_sqlite_triggers() -> None:
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_insert
        BEFORE INSERT ON user_centre_role WHEN NEW.revoked_by IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by)
        BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_update
        BEFORE UPDATE OF revoked_by ON user_centre_role
        WHEN NEW.revoked_by IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by)
        BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_delete
        BEFORE DELETE ON user WHEN EXISTS
        (SELECT 1 FROM user_centre_role WHERE revoked_by = OLD.id)
        BEGIN SELECT RAISE(ABORT, 'user is referenced by role history'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_defaults
        AFTER INSERT ON user_centre_role
        WHEN NEW.valid_from IS NULL OR NEW.valid_from = '1970-01-01 00:00:00'
        OR NEW.grant_source IS NULL BEGIN UPDATE user_centre_role SET
        valid_from = CASE WHEN valid_from IS NULL OR valid_from =
        '1970-01-01 00:00:00' THEN CURRENT_TIMESTAMP ELSE valid_from END,
        grant_source = COALESCE(grant_source, 'ADMIN') WHERE id = NEW.id; END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_valid_from_update
        BEFORE UPDATE OF valid_from ON user_centre_role
        WHEN NEW.valid_from IS NULL BEGIN SELECT RAISE(ABORT,
        'valid_from cannot be NULL'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_grant_source_update
        BEFORE UPDATE OF grant_source ON user_centre_role
        WHEN NEW.grant_source IS NULL BEGIN SELECT RAISE(ABORT,
        'grant_source cannot be NULL'); END
        """
    )


def _drop_sqlite_triggers() -> None:
    for name in (
        "trg_role_revoked_by_update",
        "trg_role_revoked_by_insert",
        "trg_role_revoked_by_delete",
        "trg_role_defaults",
        "trg_role_valid_from_update",
        "trg_role_grant_source_update",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {name}")


def _has_index(bind, name: str) -> bool:
    return any(index["name"] == name for index in sa.inspect(bind).get_indexes("user_centre_role"))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _drop_sqlite_triggers()
        table = sa.Table("user_centre_role", sa.MetaData(), autoload_with=bind)
        with op.batch_alter_table(
            "user_centre_role", recreate="always", copy_from=table
        ) as batch_op:
            batch_op.drop_constraint("uq_user_centre_role", type_="unique")
        _restore_sqlite_triggers()
    else:
        op.drop_constraint("uq_user_centre_role", "user_centre_role", type_="unique")

    if not _has_index(bind, "ix_user_centre_role_temporal"):
        op.create_index(
            "ix_user_centre_role_temporal",
            "user_centre_role",
            ["user_id", "role_id", "centre_id", "valid_from"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            "SELECT 1 FROM user_centre_role "
            "GROUP BY user_id, centre_id, role_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError("Cannot downgrade while role assignment history has duplicates.")

    if _has_index(bind, "ix_user_centre_role_temporal"):
        op.drop_index("ix_user_centre_role_temporal", table_name="user_centre_role")
    if bind.dialect.name == "sqlite":
        _drop_sqlite_triggers()
        table = sa.Table("user_centre_role", sa.MetaData(), autoload_with=bind)
        with op.batch_alter_table(
            "user_centre_role", recreate="always", copy_from=table
        ) as batch_op:
            batch_op.create_unique_constraint(
                "uq_user_centre_role", ["user_id", "centre_id", "role_id"]
            )
        _restore_sqlite_triggers()
    else:
        op.create_unique_constraint(
            "uq_user_centre_role", "user_centre_role", ["user_id", "centre_id", "role_id"]
        )
