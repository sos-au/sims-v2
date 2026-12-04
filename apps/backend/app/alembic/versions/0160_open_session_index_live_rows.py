"""Keep one open attendance session per sevadar and day for live rows only.

Imported v1 history (source LEGACY) holds days with more than one open session
and is imported unchanged, so the index no longer covers those rows.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0160_open_session_index_live_rows"
down_revision = "0159_tour_allocation_roles"
branch_labels = None
depends_on = None

TABLE = "sevadar_attendance"
INDEX = "uq_sevadar_attendance_open_session"
COLUMNS = ["sevadar_id", "business_day"]
OLD_PREDICATE = "deleted_at IS NULL AND end_time IS NULL"
# Frozen to this revision: the stored value of AttendanceSource.LEGACY.
NEW_PREDICATE = "deleted_at IS NULL AND end_time IS NULL AND source <> 'LEGACY'"


def _replace_index(predicate: str) -> None:
    op.drop_index(INDEX, table_name=TABLE)
    op.create_index(INDEX, TABLE, COLUMNS, unique=True, sqlite_where=sa.text(predicate))


def upgrade() -> None:
    _replace_index(NEW_PREDICATE)


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            "SELECT sevadar_id, business_day, COUNT(*) AS n FROM sevadar_attendance "
            f"WHERE {OLD_PREDICATE} AND business_day IS NOT NULL "
            "GROUP BY sevadar_id, business_day HAVING COUNT(*) > 1 "
            "ORDER BY sevadar_id, business_day LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot restore one open attendance session per sevadar and day: "
            f"sevadar_id={duplicate.sevadar_id} business_day={duplicate.business_day} "
            f"has {duplicate.n} open sessions. Close or void the extra open sessions, "
            "or restore a pre-upgrade backup, then downgrade again."
        )
    _replace_index(OLD_PREDICATE)
