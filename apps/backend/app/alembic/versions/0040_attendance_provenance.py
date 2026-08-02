"""Add server-owned attendance provenance metadata.

Revision ID: 0040_attendance_provenance
Revises: 0039_site_scope_recovery
"""

import sqlalchemy as sa
from alembic import op

revision = "0040_attendance_provenance"
down_revision = "0039_site_scope_recovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sevadar_attendance",
        sa.Column(
            "capture_method",
            sa.String(length=16),
            nullable=True,
        ),
    )
    op.add_column(
        "sevadar_attendance",
        sa.Column(
            "provenance_confidence",
            sa.String(length=9),
            nullable=True,
        ),
    )
    op.add_column(
        "sevadar_attendance",
        sa.Column(
            "recorded_at",
            sa.DateTime(),
            nullable=True,
        ),
    )
    op.add_column(
        "sevadar_attendance", sa.Column("card_reference", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "sevadar_attendance", sa.Column("import_batch_id", sa.String(length=36), nullable=True)
    )
    op.add_column(
        "sevadar_attendance", sa.Column("manual_reason", sa.String(length=500), nullable=True)
    )

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE sevadar_attendance SET "
            "capture_method = CASE source "
            "WHEN 'LEGACY' THEN 'IMPORT' "
            "WHEN 'QR' THEN 'CARD_SCAN' "
            "ELSE 'MANUAL_ENTRY' END, "
            "provenance_confidence = 'UNKNOWN', recorded_at = created_at"
        )
    )


def downgrade() -> None:
    op.drop_column("sevadar_attendance", "manual_reason")
    op.drop_column("sevadar_attendance", "import_batch_id")
    op.drop_column("sevadar_attendance", "card_reference")
    op.drop_column("sevadar_attendance", "recorded_at")
    op.drop_column("sevadar_attendance", "provenance_confidence")
    op.drop_column("sevadar_attendance", "capture_method")
