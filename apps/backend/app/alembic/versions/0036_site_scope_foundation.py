"""Add centre topology and effective role-placement fields.

Revision ID: 0036_site_scope_foundation
Revises: 0035_attendance_day_index
"""

import sqlalchemy as sa
from alembic import op

revision = "0036_site_scope_foundation"
down_revision = "0035_attendance_day_index"
branch_labels = None
depends_on = None

CENTRE_TYPE = sa.Enum("PARENT", "SATELLITE", name="centretype")


def _has_column(bind, table: str, column: str) -> bool:
    return any(item["name"] == column for item in sa.inspect(bind).get_columns(table))


def _has_index(bind, table: str, index: str) -> bool:
    return any(item["name"] == index for item in sa.inspect(bind).get_indexes(table))


def _has_foreign_key(bind, table: str, constrained_column: str) -> bool:
    return any(
        constrained_column in item.get("constrained_columns", [])
        for item in sa.inspect(bind).get_foreign_keys(table)
    )


def _alter_centre(add: bool) -> None:
    if add:
        columns: tuple[sa.Column, ...] = (
            sa.Column("centre_type", CENTRE_TYPE, nullable=False, server_default="PARENT"),
            sa.Column("parent_centre_id", sa.String(36), nullable=True),
            sa.Column(
                "timezone", sa.String(64), nullable=False, server_default="Australia/Melbourne"
            ),
        )
        foreign_key = "fk_centre_parent_centre"
    else:
        columns = ()
        foreign_key = "fk_centre_parent_centre"

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        if add:
            if not _has_column(bind, "centre", "centre_type"):
                op.add_column("centre", columns[0])
            if not _has_column(bind, "centre", "parent_centre_id"):
                op.execute(
                    "ALTER TABLE centre ADD COLUMN parent_centre_id VARCHAR(36) "
                    "REFERENCES centre(id)"
                )
            if not _has_column(bind, "centre", "timezone"):
                op.add_column("centre", columns[2])
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_insert "
                "BEFORE INSERT ON centre WHEN NEW.parent_centre_id IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.parent_centre_id) "
                "BEGIN SELECT RAISE(ABORT, 'invalid parent centre'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_update "
                "BEFORE UPDATE OF parent_centre_id ON centre "
                "WHEN NEW.parent_centre_id IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.parent_centre_id) "
                "BEGIN SELECT RAISE(ABORT, 'invalid parent centre'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_delete "
                "BEFORE DELETE ON centre WHEN EXISTS "
                "(SELECT 1 FROM centre WHERE parent_centre_id = OLD.id) "
                "BEGIN SELECT RAISE(ABORT, 'centre has satellites'); END"
            )
        else:
            op.execute("DROP TRIGGER IF EXISTS trg_centre_parent_update")
            op.execute("DROP TRIGGER IF EXISTS trg_centre_parent_insert")
            op.execute("DROP TRIGGER IF EXISTS trg_centre_parent_delete")
            op.drop_column("centre", "timezone")
            op.drop_column("centre", "parent_centre_id")
            op.drop_column("centre", "centre_type")
        return

    if add:
        for column in columns:
            if not _has_column(bind, "centre", column.name):
                op.add_column("centre", column)
        if not _has_foreign_key(bind, "centre", "parent_centre_id"):
            op.create_foreign_key(foreign_key, "centre", "centre", ["parent_centre_id"], ["id"])
    else:
        op.drop_constraint(foreign_key, "centre", type_="foreignkey")
        op.drop_column("centre", "timezone")
        op.drop_column("centre", "parent_centre_id")
        op.drop_column("centre", "centre_type")


def _alter_user_centre_role(add: bool) -> None:
    bind = op.get_bind()
    if add:
        columns: tuple[sa.Column, ...] = (
            sa.Column(
                "valid_from",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            ),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("revoked_by", sa.String(36), nullable=True),
            sa.Column("grant_source", sa.String(32), nullable=False, server_default="ADMIN"),
        )
    else:
        columns = ()

    if bind.dialect.name == "sqlite":
        if add:
            valid_from = sa.Column(
                "valid_from",
                sa.DateTime(),
                nullable=False,
                server_default="1970-01-01 00:00:00",
            )
            if not _has_column(bind, "user_centre_role", "valid_from"):
                op.add_column("user_centre_role", valid_from)
            if not _has_column(bind, "user_centre_role", "revoked_at"):
                op.add_column("user_centre_role", columns[1])
            if not _has_column(bind, "user_centre_role", "revoked_by"):
                op.execute(
                    "ALTER TABLE user_centre_role ADD COLUMN revoked_by VARCHAR(36) "
                    "REFERENCES user(id)"
                )
            if not _has_column(bind, "user_centre_role", "grant_source"):
                op.add_column("user_centre_role", columns[3])
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_insert "
                "BEFORE INSERT ON user_centre_role WHEN NEW.revoked_by IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by) "
                "BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_update "
                "BEFORE UPDATE OF revoked_by ON user_centre_role "
                "WHEN NEW.revoked_by IS NOT NULL "
                "AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by) "
                "BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_delete "
                "BEFORE DELETE ON user WHEN EXISTS "
                "(SELECT 1 FROM user_centre_role WHERE revoked_by = OLD.id) "
                "BEGIN SELECT RAISE(ABORT, 'user is referenced by role history'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_defaults "
                "AFTER INSERT ON user_centre_role "
                "WHEN NEW.valid_from IS NULL OR NEW.valid_from = '1970-01-01 00:00:00' "
                "OR NEW.grant_source IS NULL BEGIN UPDATE user_centre_role SET "
                "valid_from = CASE WHEN valid_from IS NULL OR valid_from = "
                "'1970-01-01 00:00:00' THEN CURRENT_TIMESTAMP ELSE valid_from END, "
                "grant_source = COALESCE(grant_source, 'ADMIN') WHERE id = NEW.id; END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_valid_from_update "
                "BEFORE UPDATE OF valid_from ON user_centre_role "
                "WHEN NEW.valid_from IS NULL BEGIN SELECT RAISE(ABORT, "
                "'valid_from cannot be NULL'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS trg_role_grant_source_update "
                "BEFORE UPDATE OF grant_source ON user_centre_role "
                "WHEN NEW.grant_source IS NULL BEGIN SELECT RAISE(ABORT, "
                "'grant_source cannot be NULL'); END"
            )
        else:
            op.execute("DROP TRIGGER IF EXISTS trg_role_revoked_by_update")
            op.execute("DROP TRIGGER IF EXISTS trg_role_revoked_by_insert")
            op.execute("DROP TRIGGER IF EXISTS trg_role_revoked_by_delete")
            op.execute("DROP TRIGGER IF EXISTS trg_role_defaults")
            op.execute("DROP TRIGGER IF EXISTS trg_role_valid_from_update")
            op.execute("DROP TRIGGER IF EXISTS trg_role_grant_source_update")
            op.drop_column("user_centre_role", "grant_source")
            op.drop_column("user_centre_role", "revoked_by")
            op.drop_column("user_centre_role", "revoked_at")
            op.drop_column("user_centre_role", "valid_from")
        return

    if add:
        for column in columns:
            if not _has_column(bind, "user_centre_role", column.name):
                op.add_column("user_centre_role", column)
        if not _has_foreign_key(bind, "user_centre_role", "revoked_by"):
            op.create_foreign_key(
                "fk_user_centre_role_revoked_by",
                "user_centre_role",
                "user",
                ["revoked_by"],
                ["id"],
            )
    else:
        op.drop_constraint("fk_user_centre_role_revoked_by", "user_centre_role", type_="foreignkey")
        op.drop_column("user_centre_role", "grant_source")
        op.drop_column("user_centre_role", "revoked_by")
        op.drop_column("user_centre_role", "revoked_at")
        op.drop_column("user_centre_role", "valid_from")


def upgrade() -> None:
    bind = op.get_bind()
    had_timezone = _has_column(bind, "centre", "timezone")
    _alter_centre(add=True)
    if not _has_index(bind, "centre", "ix_centre_parent_centre_id"):
        op.create_index("ix_centre_parent_centre_id", "centre", ["parent_centre_id"])

    timezone_values = (
        bind.execute(sa.text("SELECT DISTINCT timezone FROM centre WHERE timezone IS NOT NULL"))
        .scalars()
        .all()
    )
    preserve_custom_timezones = had_timezone and any(
        value != "Australia/Melbourne" for value in timezone_values
    )
    timezone_filter = (
        " WHERE timezone IS NULL OR timezone = 'Australia/Melbourne'"
        if preserve_custom_timezones
        else ""
    )
    bind.execute(
        sa.text(
            "UPDATE centre SET timezone = CASE state "
            "WHEN 'VIC' THEN 'Australia/Melbourne' "
            "WHEN 'NSW' THEN 'Australia/Sydney' "
            "WHEN 'ACT' THEN 'Australia/Sydney' "
            "WHEN 'QLD' THEN 'Australia/Brisbane' "
            "WHEN 'SA' THEN 'Australia/Adelaide' "
            "WHEN 'WA' THEN 'Australia/Perth' "
            "WHEN 'TAS' THEN 'Australia/Hobart' "
            "WHEN 'NT' THEN 'Australia/Darwin' "
            "ELSE 'Australia/Melbourne' END" + timezone_filter
        )
    )

    _alter_user_centre_role(add=True)
    bind.execute(
        sa.text(
            "UPDATE user_centre_role SET valid_from = CURRENT_TIMESTAMP "
            "WHERE valid_from IS NULL OR valid_from = '1970-01-01 00:00:00'"
        )
    )
    bind.execute(
        sa.text("UPDATE user_centre_role SET grant_source = 'ADMIN' WHERE grant_source IS NULL")
    )
    if not _has_index(bind, "user_centre_role", "ix_user_centre_role_valid_from"):
        op.create_index("ix_user_centre_role_valid_from", "user_centre_role", ["valid_from"])
    if not _has_index(bind, "user_centre_role", "ix_user_centre_role_revoked_at"):
        op.create_index("ix_user_centre_role_revoked_at", "user_centre_role", ["revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_user_centre_role_revoked_at", table_name="user_centre_role")
    op.drop_index("ix_user_centre_role_valid_from", table_name="user_centre_role")
    _alter_user_centre_role(add=False)
    op.drop_index("ix_centre_parent_centre_id", table_name="centre")
    _alter_centre(add=False)
