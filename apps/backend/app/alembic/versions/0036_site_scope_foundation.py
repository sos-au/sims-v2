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
            op.add_column("centre", columns[0])
            op.execute(
                "ALTER TABLE centre ADD COLUMN parent_centre_id VARCHAR(36) REFERENCES centre(id)"
            )
            op.add_column("centre", columns[2])
        else:
            op.drop_column("centre", "timezone")
            op.drop_column("centre", "parent_centre_id")
            op.drop_column("centre", "centre_type")
        return

    if add:
        for column in columns:
            op.add_column("centre", column)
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
            op.add_column("user_centre_role", columns[0])
            op.add_column("user_centre_role", columns[1])
            op.execute(
                "ALTER TABLE user_centre_role ADD COLUMN revoked_by VARCHAR(36) REFERENCES user(id)"
            )
            op.add_column("user_centre_role", columns[3])
        else:
            op.drop_column("user_centre_role", "grant_source")
            op.drop_column("user_centre_role", "revoked_by")
            op.drop_column("user_centre_role", "revoked_at")
            op.drop_column("user_centre_role", "valid_from")
        return

    if add:
        for column in columns:
            op.add_column("user_centre_role", column)
        op.create_foreign_key(
            "fk_user_centre_role_revoked_by", "user_centre_role", "user", ["revoked_by"], ["id"]
        )
    else:
        op.drop_constraint("fk_user_centre_role_revoked_by", "user_centre_role", type_="foreignkey")
        op.drop_column("user_centre_role", "grant_source")
        op.drop_column("user_centre_role", "revoked_by")
        op.drop_column("user_centre_role", "revoked_at")
        op.drop_column("user_centre_role", "valid_from")


def upgrade() -> None:
    _alter_centre(add=True)
    op.create_index("ix_centre_parent_centre_id", "centre", ["parent_centre_id"])

    bind = op.get_bind()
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
            "ELSE 'Australia/Melbourne' END"
        )
    )

    _alter_user_centre_role(add=True)
    op.create_index("ix_user_centre_role_valid_from", "user_centre_role", ["valid_from"])
    op.create_index("ix_user_centre_role_revoked_at", "user_centre_role", ["revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_user_centre_role_revoked_at", table_name="user_centre_role")
    op.drop_index("ix_user_centre_role_valid_from", table_name="user_centre_role")
    _alter_user_centre_role(add=False)
    op.drop_index("ix_centre_parent_centre_id", table_name="centre")
    _alter_centre(add=False)
