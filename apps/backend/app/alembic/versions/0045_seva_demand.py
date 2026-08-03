"""Create seva_demand table + seed Decision 029 permission codes.

Revision ID: 0045_seva_demand
Revises: 0044_sangat_attendance_integrity
"""

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id, permission_module
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0045_seva_demand"
down_revision = "0044_sangat_attendance_integrity"
branch_labels = None
depends_on = None

C36 = sa.String(36)

SEVA_DEMAND_PERMS = [
    c for c in PERMISSIONS if permission_module(c) in {"seva_demand", "reports"}
]


def upgrade() -> None:
    bind = op.get_bind()
    op.create_table(
        "seva_demand",
        sa.Column("id", C36, primary_key=True),
        sa.Column("event_id", C36, sa.ForeignKey("event.id"), nullable=False),
        sa.Column("seva_area_id", C36, sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column("required_count", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_seva_demand_event_id", "seva_demand", ["event_id"])
    op.create_index("ix_seva_demand_seva_area_id", "seva_demand", ["seva_area_id"])

    # Unique among active rows. SQLite supports partial indexes; MySQL relies on
    # service-layer checks (Decision 028) until a dialect-safe unique lands.
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE UNIQUE INDEX uq_seva_demand_event_area_active "
            "ON seva_demand (event_id, seva_area_id) WHERE deleted_at IS NULL"
        )

    seed_permissions(op.get_bind(), SEVA_DEMAND_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in SEVA_DEMAND_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))

    if bind.dialect.name == "sqlite":
        op.execute("DROP INDEX IF EXISTS uq_seva_demand_event_area_active")
    op.drop_index("ix_seva_demand_seva_area_id", table_name="seva_demand")
    op.drop_index("ix_seva_demand_event_id", table_name="seva_demand")
    op.drop_table("seva_demand")
