"""Add server-owned attendance provenance metadata.

Revision ID: 0040_attendance_provenance
Revises: 0039_site_scope_recovery
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from alembic import op

revision = "0040_attendance_provenance"
down_revision = "0039_site_scope_recovery"
branch_labels = None
depends_on = None

_STATE_TIMEZONES = {
    "VIC": "Australia/Melbourne",
    "NSW": "Australia/Sydney",
    "ACT": "Australia/Sydney",
    "QLD": "Australia/Brisbane",
    "SA": "Australia/Adelaide",
    "WA": "Australia/Perth",
    "TAS": "Australia/Hobart",
    "NT": "Australia/Darwin",
}


def _parse_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None)


def _centre_timezone(configured: str | None, state: str | None) -> ZoneInfo:
    timezone = configured or _STATE_TIMEZONES.get((state or "").upper(), "Australia/Melbourne")
    return ZoneInfo(timezone)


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
    op.add_column("sevadar_attendance", sa.Column("event_time", sa.DateTime(), nullable=True))
    op.add_column("sevadar_attendance", sa.Column("event_end_time", sa.DateTime(), nullable=True))
    op.add_column("sevadar_attendance", sa.Column("business_day", sa.Date(), nullable=True))

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE sevadar_attendance SET "
            "capture_method = 'IMPORT', "
            "provenance_confidence = 'UNKNOWN', recorded_at = created_at"
        )
    )

    rows = list(
        bind.execute(
            sa.text(
                "SELECT a.id, a.start_time, a.end_time, c.timezone, c.state "
                "FROM sevadar_attendance a "
                "JOIN sevadar s ON s.id = a.sevadar_id "
                "JOIN member m ON m.id = s.member_id "
                "JOIN centre c ON c.id = m.centre_id"
            )
        ).mappings()
    )
    for row in rows:
        local_start = _parse_datetime(row["start_time"])
        if local_start is None:
            continue
        timezone = _centre_timezone(row["timezone"], row["state"])
        start = local_start.replace(tzinfo=timezone)
        end = _parse_datetime(row["end_time"])
        event_end = (
            end.replace(tzinfo=timezone).astimezone(UTC).replace(tzinfo=None) if end else None
        )
        bind.execute(
            sa.text(
                "UPDATE sevadar_attendance SET event_time = :event_time, "
                "event_end_time = :event_end_time, business_day = :business_day "
                "WHERE id = :id"
            ),
            {
                "id": row["id"],
                "event_time": start.astimezone(UTC).replace(tzinfo=None),
                "event_end_time": event_end,
                "business_day": local_start.date(),
            },
        )

    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE TRIGGER trg_attendance_provenance_required_insert "
            "BEFORE INSERT ON sevadar_attendance "
            "WHEN NEW.capture_method IS NULL OR NEW.provenance_confidence IS NULL "
            "OR NEW.recorded_at IS NULL BEGIN SELECT RAISE(ABORT, "
            "'attendance provenance is required'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_attendance_provenance_required_update "
            "BEFORE UPDATE OF capture_method, provenance_confidence, recorded_at "
            "ON sevadar_attendance "
            "WHEN NEW.capture_method IS NULL OR NEW.provenance_confidence IS NULL "
            "OR NEW.recorded_at IS NULL BEGIN SELECT RAISE(ABORT, "
            "'attendance provenance is required'); END"
        )
    else:
        op.alter_column(
            "sevadar_attendance",
            "capture_method",
            existing_type=sa.String(length=16),
            nullable=False,
        )
        op.alter_column(
            "sevadar_attendance",
            "provenance_confidence",
            existing_type=sa.String(length=9),
            nullable=False,
        )
        op.alter_column(
            "sevadar_attendance", "recorded_at", existing_type=sa.DateTime(), nullable=False
        )


def downgrade() -> None:
    bind = op.get_bind()
    populated = bind.execute(
        sa.text(
            "SELECT 1 FROM sevadar_attendance WHERE capture_method IS NOT NULL "
            "OR provenance_confidence IS NOT NULL OR recorded_at IS NOT NULL "
            "OR event_time IS NOT NULL OR event_end_time IS NOT NULL "
            "OR business_day IS NOT NULL LIMIT 1"
        )
    ).first()
    if populated:
        raise RuntimeError("cannot downgrade attendance provenance without losing event metadata")
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_attendance_provenance_required_update")
        op.execute("DROP TRIGGER IF EXISTS trg_attendance_provenance_required_insert")
    op.drop_column("sevadar_attendance", "business_day")
    op.drop_column("sevadar_attendance", "event_end_time")
    op.drop_column("sevadar_attendance", "event_time")
    op.drop_column("sevadar_attendance", "manual_reason")
    op.drop_column("sevadar_attendance", "import_batch_id")
    op.drop_column("sevadar_attendance", "card_reference")
    op.drop_column("sevadar_attendance", "recorded_at")
    op.drop_column("sevadar_attendance", "provenance_confidence")
    op.drop_column("sevadar_attendance", "capture_method")
