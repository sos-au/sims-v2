"""Enforce one active temporary card assignment per subject."""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0107_temporary_card_active_assignment"
down_revision = "0106_attendance_reconciliation_integrity"
branch_labels = None
depends_on = None

INDEX = "uq_temp_card_active_subject"


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    bind.execute(
        sa.text(
            "UPDATE temporary_card_assignment SET status = 'EXPIRED', assigned_to = :now "
            "WHERE status = 'ASSIGNED' AND expires_at IS NOT NULL AND expires_at <= :now"
        ),
        {"now": now},
    )
    duplicate = bind.execute(
        sa.text(
            "SELECT temporary_subject_id, COUNT(*) AS row_count "
            "FROM temporary_card_assignment WHERE status = 'ASSIGNED' "
            "GROUP BY temporary_subject_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce one active temporary card assignment: "
            f"temporary_subject_id={duplicate.temporary_subject_id} "
            f"count={duplicate.row_count}"
        )

    if bind.dialect.name == "mysql":
        op.add_column(
            "temporary_card_assignment",
            sa.Column(
                "active_subject_key",
                sa.String(36),
                sa.Computed(
                    "CASE WHEN status = 'ASSIGNED' THEN temporary_subject_id ELSE NULL END",
                    persisted=True,
                ),
                nullable=True,
            ),
        )
        op.create_index(INDEX, "temporary_card_assignment", ["active_subject_key"], unique=True)
        return

    op.create_index(
        INDEX,
        "temporary_card_assignment",
        ["temporary_subject_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ASSIGNED'"),
        postgresql_where=sa.text("status = 'ASSIGNED'"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.drop_index(INDEX, table_name="temporary_card_assignment")
    if bind.dialect.name == "mysql":
        op.drop_column("temporary_card_assignment", "active_subject_key")
