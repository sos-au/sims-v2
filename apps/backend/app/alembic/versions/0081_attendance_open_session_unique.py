"""Enforce one open attendance session per sevadar and business day."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0081_attendance_open_session_unique"
down_revision = "0080_sevadar_profile_export"
branch_labels = None
depends_on = None

INDEX = "uq_sevadar_attendance_open_session"


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    predicate = "deleted_at IS NULL AND end_time IS NULL"
    duplicate = bind.execute(
        sa.text(
            "SELECT sevadar_id, business_day, COUNT(*) AS n "
            "FROM sevadar_attendance "
            "WHERE deleted_at IS NULL AND end_time IS NULL AND business_day IS NOT NULL "
            "GROUP BY sevadar_id, business_day HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce one open attendance session: "
            f"duplicate sevadar_id={duplicate.sevadar_id} "
            f"business_day={duplicate.business_day} count={duplicate.n}"
        )
    if dialect == "mysql":
        op.add_column(
            "sevadar_attendance",
            sa.Column(
                "open_session_key",
                sa.String(128),
                sa.Computed(
                    "CASE WHEN deleted_at IS NULL AND end_time IS NULL "
                    "AND business_day IS NOT NULL THEN "
                    "CONCAT(sevadar_id, ':', DATE_FORMAT(business_day, '%Y-%m-%d')) "
                    "ELSE NULL END",
                    persisted=True,
                ),
                nullable=True,
            ),
        )
        op.create_index(INDEX, "sevadar_attendance", ["open_session_key"], unique=True)
        return

    op.create_index(
        INDEX,
        "sevadar_attendance",
        ["sevadar_id", "business_day"],
        unique=True,
        sqlite_where=sa.text(predicate),
        postgresql_where=sa.text(predicate),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        op.drop_index(INDEX, table_name="sevadar_attendance")
        op.drop_column("sevadar_attendance", "open_session_key")
        return
    op.drop_index(INDEX, table_name="sevadar_attendance")
