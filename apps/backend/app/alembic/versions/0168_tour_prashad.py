"""Per-event Prashad sessions and individual admission and distribution records."""

import sqlalchemy as sa
from alembic import op

revision = "0168_tour_prashad"
down_revision = "0167_report_permissions"
branch_labels = None
depends_on = None


def _audit():
    return (
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_by", sa.String(36), index=True),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "prashad_session",
        *_audit(),
        sa.Column("event_id", sa.String(36), sa.ForeignKey("event.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("mode", sa.String(24), nullable=False),
        sa.Column("excluded_area_ids", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("event_id", "day", "name", name="uq_prashad_session"),
        sa.CheckConstraint(
            "mode IN ('sevadars_only','sevadars_and_family')", name="ck_prashad_mode"
        ),
    )
    op.create_table(
        "prashad_registration",
        *_audit(),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("prashad_session.id"), nullable=False),
        sa.Column("person_key", sa.String(80), nullable=False),
        sa.Column("sponsor_key", sa.String(80)),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("relationship", sa.String(50)),
        sa.Column("pass_code", sa.String(64), nullable=False, unique=True),
        sa.Column("checked_in_at", sa.DateTime(timezone=True)),
        sa.Column("received_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("session_id", "person_key", name="uq_prashad_person"),
        sa.CheckConstraint(
            "received_at IS NULL OR checked_in_at IS NOT NULL", name="ck_prashad_present"
        ),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT 1 FROM prashad_session LIMIT 1")).first():
        raise RuntimeError("Cannot discard Prashad registrations. Restore a pre-upgrade backup.")
    op.drop_table("prashad_registration")
    op.drop_table("prashad_session")
