"""Add manual verification state to sevadar certificates.

Revision ID: 0110_certificate_manual_verification
Revises: 0109_attendance_retention_followup
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0110_certificate_manual_verification"
down_revision = "0109_attendance_retention_followup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sevadar_certificate") as batch_op:
        batch_op.add_column(
            sa.Column(
                "manually_verified",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(sa.Column("manually_verified_at", sa.DateTime(), nullable=True))
        batch_op.add_column(
            sa.Column("manually_verified_by", sa.String(length=36), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_sevadar_certificate_manually_verified_by",
            "user",
            ["manually_verified_by"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("sevadar_certificate") as batch_op:
        batch_op.drop_constraint(
            "fk_sevadar_certificate_manually_verified_by", type_="foreignkey"
        )
        batch_op.drop_column("manually_verified_by")
        batch_op.drop_column("manually_verified_at")
        batch_op.drop_column("manually_verified")
