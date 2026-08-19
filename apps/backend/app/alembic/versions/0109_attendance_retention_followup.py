"""Repair retention backfill for databases that already applied 0108."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0109_attendance_retention_followup"
down_revision = "0108_attendance_retention_and_open_checkin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    legacy_subjects = bind.execute(
        sa.text(
            "SELECT DISTINCT temporary_subject_id FROM temporary_card_assignment "
            "WHERE event_id IS NULL OR session_key IS NULL "
            "OR TRIM(event_id) = '' OR TRIM(session_key) = ''"
        )
    ).scalars()
    subject_ids = list(legacy_subjects)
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
    for subject_id in subject_ids:
        row = bind.execute(
            sa.text("SELECT collected_at FROM temporary_attendance_subject WHERE id = :id"),
            {"id": subject_id},
        ).first()
        if row is None:
            continue
        collected_at = row.collected_at
        if isinstance(collected_at, str):
            collected_at = datetime.fromisoformat(collected_at.replace("Z", "+00:00"))
        if collected_at.tzinfo is None:
            collected_at = collected_at.replace(tzinfo=UTC)
        activity = bind.execute(
            sa.text(
                "SELECT MAX(assigned_to) AS last_closed, MAX(assigned_from) AS last_started "
                "FROM temporary_card_assignment WHERE temporary_subject_id = :id"
            ),
            {"id": subject_id},
        ).first()
        activity_times = [activity.last_closed, activity.last_started]
        parsed = []
        for value in activity_times:
            if isinstance(value, str):
                value = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if value is not None and value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            if value is not None:
                parsed.append(value)
        start = max([collected_at, *parsed])
        review_due_at = min(start + timedelta(days=365), collected_at + timedelta(days=730))
        bind.execute(
            sa.text(
                "UPDATE temporary_attendance_subject SET review_due_at = :review_due_at "
                "WHERE id = :id"
            ),
            {"id": subject_id, "review_due_at": review_due_at},
        )


def downgrade() -> None:
    pass
