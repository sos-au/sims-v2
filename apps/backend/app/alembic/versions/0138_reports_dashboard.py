"""Create saved_query, dashboard, and dashboard_card tables; seed permissions.

Revision ID: 0138_reports_dashboard
Revises: 0137_sangat_attendance_delete_permission
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0138_reports_dashboard"
down_revision = "0137_sangat_attendance_delete_permission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "saved_query",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("sql", sa.Text, nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.create_table(
        "dashboard",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.create_table(
        "dashboard_card",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "dashboard_id",
            sa.String(36),
            sa.ForeignKey("dashboard.id"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "saved_query_id",
            sa.String(36),
            sa.ForeignKey("saved_query.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("position", sa.Integer, nullable=False, default=0),
        sa.Column("chart_type", sa.String(20), nullable=False, default="table"),
        sa.Column("chart_config", sa.Text, nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    from app.services.auth import seed_rbac

    seed_rbac(op.get_bind())


def downgrade() -> None:
    op.drop_table("dashboard_card")
    op.drop_table("dashboard")
    op.drop_table("saved_query")
