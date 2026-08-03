"""Add centre-scoped Master Tour cycle foundation.

Revision ID: 0042_tour_cycle_foundation
Revises: 0041_updated_at_integrity
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0042_tour_cycle_foundation"
down_revision = "0041_updated_at_integrity"
branch_labels = None
depends_on = None

TOUR_PERMISSIONS = ["tour.read", "tour.manage"]


def _update_trigger(add: bool) -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "sqlite":
        if add:
            op.execute(
                'CREATE TRIGGER IF NOT EXISTS "trg_tour_cycle_updated_at" '
                'AFTER UPDATE ON "tour_cycle" FOR EACH ROW '
                'WHEN NEW."updated_at" = OLD."updated_at" BEGIN '
                "UPDATE \"tour_cycle\" SET \"updated_at\" = STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
                'WHERE "id" = NEW."id"; END'
            )
        else:
            op.execute('DROP TRIGGER IF EXISTS "trg_tour_cycle_updated_at"')
        return
    if dialect == "mysql":
        op.execute("DROP TRIGGER IF EXISTS `trg_tour_cycle_updated_at`")
        if add:
            op.execute(
                "CREATE TRIGGER `trg_tour_cycle_updated_at` BEFORE UPDATE ON `tour_cycle` "
                "FOR EACH ROW BEGIN IF NEW.`updated_at` = OLD.`updated_at` THEN "
                "SET NEW.`updated_at` = UTC_TIMESTAMP(6); END IF; END"
            )
        return
    raise RuntimeError(f"tour cycle timestamp integrity is not implemented for {dialect}")


def upgrade() -> None:
    seed_permissions(op.get_bind(), TOUR_PERMISSIONS)
    op.create_table(
        "tour_cycle",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("cycle_year", sa.Integer(), nullable=False),
        sa.Column("eoi_open_at", sa.DateTime(), nullable=False),
        sa.Column("eoi_close_at", sa.DateTime(), nullable=False),
        sa.Column("attendance_cutoff_at", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="DRAFT", nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "cycle_year >= 2000 AND cycle_year <= 2100", name="ck_tour_cycle_year_range"
        ),
        sa.CheckConstraint("eoi_close_at > eoi_open_at", name="ck_tour_cycle_eoi_window"),
        sa.CheckConstraint(
            "attendance_cutoff_at >= eoi_close_at", name="ck_tour_cycle_attendance_cutoff"
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'OPEN', 'FREEZE_REQUESTED', 'FROZEN', 'PUBLISHED', "
            "'CANCELLED', 'ABANDONED')",
            name="ck_tour_cycle_status",
        ),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("centre_id", "cycle_year", name="uq_tour_cycle_centre_year"),
    )
    op.create_index("ix_tour_cycle_centre_id", "tour_cycle", ["centre_id"])
    op.create_index("ix_tour_cycle_cycle_year", "tour_cycle", ["cycle_year"])
    op.create_index("ix_tour_cycle_status", "tour_cycle", ["status"])
    _update_trigger(add=True)


def downgrade() -> None:
    bind = op.get_bind()
    _update_trigger(add=False)
    op.drop_index("ix_tour_cycle_status", table_name="tour_cycle")
    op.drop_index("ix_tour_cycle_cycle_year", table_name="tour_cycle")
    op.drop_index("ix_tour_cycle_centre_id", table_name="tour_cycle")
    op.drop_table("tour_cycle")
    permission_ids = [permission_id(code) for code in TOUR_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
