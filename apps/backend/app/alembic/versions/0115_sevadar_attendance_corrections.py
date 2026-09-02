"""Sevadar attendance void/supersede correction columns."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.services.auth import seed_permissions

revision = "0115_sevadar_attendance_corrections"
down_revision = "0114_merge_certificate_and_role_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    void_reason = sa.Column("void_reason", sa.String(500), nullable=True)
    superseded_by_id = sa.Column("superseded_by_id", sa.String(36), nullable=True)
    corrects_attendance_id = sa.Column("corrects_attendance_id", sa.String(36), nullable=True)
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sevadar_attendance", recreate="always") as batch_op:
            batch_op.add_column(void_reason)
            batch_op.add_column(superseded_by_id)
            batch_op.add_column(corrects_attendance_id)
            batch_op.create_foreign_key(
                "fk_sevadar_attendance_superseded_by",
                "sevadar_attendance",
                ["superseded_by_id"],
                ["id"],
            )
            batch_op.create_foreign_key(
                "fk_sevadar_attendance_corrects",
                "sevadar_attendance",
                ["corrects_attendance_id"],
                ["id"],
            )
    else:
        op.add_column("sevadar_attendance", void_reason)
        op.add_column("sevadar_attendance", superseded_by_id)
        op.add_column("sevadar_attendance", corrects_attendance_id)
        op.create_foreign_key(
            "fk_sevadar_attendance_superseded_by",
            "sevadar_attendance",
            "sevadar_attendance",
            ["superseded_by_id"],
            ["id"],
        )
        op.create_foreign_key(
            "fk_sevadar_attendance_corrects",
            "sevadar_attendance",
            "sevadar_attendance",
            ["corrects_attendance_id"],
            ["id"],
        )
    seed_permissions(bind, ["attendance.delete"])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sevadar_attendance", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_sevadar_attendance_corrects", type_="foreignkey")
            batch_op.drop_constraint("fk_sevadar_attendance_superseded_by", type_="foreignkey")
            batch_op.drop_column("corrects_attendance_id")
            batch_op.drop_column("superseded_by_id")
            batch_op.drop_column("void_reason")
    else:
        op.drop_constraint(
            "fk_sevadar_attendance_corrects",
            "sevadar_attendance",
            type_="foreignkey",
        )
        op.drop_constraint(
            "fk_sevadar_attendance_superseded_by", "sevadar_attendance", type_="foreignkey"
        )
        op.drop_column("sevadar_attendance", "corrects_attendance_id")
        op.drop_column("sevadar_attendance", "superseded_by_id")
        op.drop_column("sevadar_attendance", "void_reason")
