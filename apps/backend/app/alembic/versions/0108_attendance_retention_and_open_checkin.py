"""Backfill temporary-subject retention and retire unscoped legacy cards."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0108_attendance_retention_and_open_checkin"
down_revision = "0107_temporary_card_active_assignment"
branch_labels = None
depends_on = None


INDEX = "uq_temp_attendance_open_day"


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    bind.execute(
        sa.text(
            "UPDATE temporary_card_assignment SET status = 'EXPIRED', assigned_to = :now "
            "WHERE status = 'ASSIGNED' AND (event_id IS NULL OR session_key IS NULL "
            "OR TRIM(event_id) = '' OR TRIM(session_key) = '')"
        ),
        {"now": now},
    )
    bind.execute(
        sa.text(
            "UPDATE temporary_card_assignment SET bearer_nonce_digest = bearer_digest "
            "WHERE status = 'ASSIGNED' AND bearer_nonce_digest IS NULL"
        )
    )
    subjects = bind.execute(
        sa.text(
            "SELECT s.id, s.collected_at, MAX(a.assigned_to) AS last_closed, "
            "MAX(a.assigned_from) AS last_started "
            "FROM temporary_attendance_subject s "
            "LEFT JOIN temporary_card_assignment a ON a.temporary_subject_id = s.id "
            "WHERE s.review_due_at IS NULL GROUP BY s.id, s.collected_at"
        )
    ).all()
    for subject in subjects:
        collected_at = subject.collected_at
        if isinstance(collected_at, str):
            collected_at = datetime.fromisoformat(collected_at.replace("Z", "+00:00"))
        if collected_at.tzinfo is None:
            collected_at = collected_at.replace(tzinfo=UTC)
        assignment_times = [subject.last_closed, subject.last_started]
        parsed_assignment_times = []
        for assignment_at in assignment_times:
            if isinstance(assignment_at, str):
                assignment_at = datetime.fromisoformat(assignment_at.replace("Z", "+00:00"))
            if assignment_at is not None and assignment_at.tzinfo is None:
                assignment_at = assignment_at.replace(tzinfo=UTC)
            if assignment_at is not None:
                parsed_assignment_times.append(assignment_at)
        retention_start = max([collected_at, *parsed_assignment_times])
        review_due_at = min(
            retention_start + timedelta(days=365),
            collected_at + timedelta(days=730),
        )
        bind.execute(
            sa.text(
                "UPDATE temporary_attendance_subject SET review_due_at = :review_due_at "
                "WHERE id = :id"
            ),
            {
                "id": subject.id,
                "review_due_at": review_due_at,
            },
        )
    duplicate = bind.execute(
        sa.text(
            "SELECT temporary_subject_id, business_day, COUNT(*) AS row_count "
            "FROM temporary_subject_attendance "
            "WHERE deleted_at IS NULL AND event_end_time IS NULL AND business_day IS NOT NULL "
            "GROUP BY temporary_subject_id, business_day HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    null_day = bind.execute(
        sa.text(
            "SELECT id FROM temporary_subject_attendance "
            "WHERE deleted_at IS NULL AND event_end_time IS NULL AND business_day IS NULL "
            "LIMIT 1"
        )
    ).first()
    if null_day is not None:
        raise RuntimeError(
            "Cannot enforce one open temporary attendance row with NULL business_day: "
            f"temporary_subject_attendance={null_day.id}"
        )
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce one open temporary attendance row: "
            f"temporary_subject_id={duplicate.temporary_subject_id} "
            f"business_day={duplicate.business_day} count={duplicate.row_count}"
        )
    if bind.dialect.name in {"sqlite", "postgresql"}:
        op.create_index(
            INDEX,
            "temporary_subject_attendance",
            ["temporary_subject_id", "business_day"],
            unique=True,
            sqlite_where=sa.text("deleted_at IS NULL AND event_end_time IS NULL"),
            postgresql_where=sa.text("deleted_at IS NULL AND event_end_time IS NULL"),
        )
    elif bind.dialect.name == "mysql":
        op.add_column(
            "temporary_subject_attendance",
            sa.Column(
                "open_business_day_key",
                sa.String(64),
                sa.Computed(
                    "CASE WHEN deleted_at IS NULL AND event_end_time IS NULL "
                    "THEN CONCAT(temporary_subject_id, ':', business_day) ELSE NULL END",
                    persisted=True,
                ),
                nullable=True,
            ),
        )
        op.create_index(
            INDEX,
            "temporary_subject_attendance",
            ["open_business_day_key"],
            unique=True,
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect in {"sqlite", "postgresql"}:
        op.drop_index(INDEX, table_name="temporary_subject_attendance")
    elif dialect == "mysql":
        op.drop_index(INDEX, table_name="temporary_subject_attendance")
        op.drop_column("temporary_subject_attendance", "open_business_day_key")
