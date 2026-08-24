"""Add certificate review and explicit waiver state for check-in gates."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0103_certificate_gate_review_state"
down_revision = "0102_centre_topology_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sevadar_certificate",
        sa.Column(
            "review_status", sa.String(length=16), nullable=False, server_default="NOT_SIGHTED"
        ),
    )
    op.add_column("sevadar_certificate", sa.Column("waived_at", sa.DateTime(), nullable=True))
    op.add_column(
        "sevadar_certificate", sa.Column("waiver_note", sa.String(length=255), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("sevadar_certificate", "waiver_note")
    op.drop_column("sevadar_certificate", "waived_at")
    op.drop_column("sevadar_certificate", "review_status")
