"""Shared report definitions for one Prashad event, never roster snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0169_prashad_reports"
down_revision = "0168_tour_prashad"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prashad_report",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_by", sa.String(36), index=True),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("prashad_session.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("session_id", "name", name="uq_prashad_report_name"),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM prashad_report LIMIT 1")).first():
        raise RuntimeError("Cannot discard saved Prashad reports. Restore a pre-upgrade backup.")
    op.drop_table("prashad_report")
