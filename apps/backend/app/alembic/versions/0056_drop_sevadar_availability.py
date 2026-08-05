"""Drop retired sevadar_availability table (Plan 24 / Decision 028).

Revision ID: 0056_drop_sevadar_availability
Revises: 0055_login_throttle

Forward cleanup after RETIREMENT_ACTIVE. Revision 0002_sevadar_availability remains
labelled archive evidence of historical schema creation.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0056_drop_sevadar_availability"
down_revision = "0055_login_throttle"
branch_labels = None
depends_on = None

_TABLE = "sevadar_availability"
_INDEX = "ix_sevadar_availability_sevadar_id"

CHAR36 = sa.String(36)


def _has_table(bind) -> bool:
    return _TABLE in inspect(bind).get_table_names()


def _has_index(bind) -> bool:
    if not _has_table(bind):
        return False
    return any(index.get("name") == _INDEX for index in inspect(bind).get_indexes(_TABLE))


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table(bind):
        return
    mysql_locked = bind.dialect.name == "mysql"
    if bind.dialect.name == "sqlite":
        # A no-op write starts Alembic's managed SQLite transaction as a writer,
        # preventing another connection from inserting after the count check.
        bind.execute(sa.text(f"UPDATE {_TABLE} SET id = id WHERE 1 = 0"))
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text(f"LOCK TABLE {_TABLE} IN ACCESS EXCLUSIVE MODE"))
    elif mysql_locked:
        bind.execute(sa.text(f"LOCK TABLES {_TABLE} WRITE"))
    try:
        row_count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar_one()
        if row_count:
            raise RuntimeError(
                f"Cannot retire {_TABLE}: {row_count} row(s) require reconciliation "
                "and disposal approval"
            )
        if _has_index(bind):
            op.drop_index(_INDEX, table_name=_TABLE)
        op.drop_table(_TABLE)
    finally:
        if mysql_locked:
            bind.execute(sa.text("UNLOCK TABLES"))


def downgrade() -> None:
    """Recreate empty archive table only; never restore operational availability writers."""
    bind = op.get_bind()
    if _has_table(bind):
        return
    op.create_table(
        _TABLE,
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column(
            "weekday",
            sa.Enum("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN", name="weekday"),
            nullable=False,
        ),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("sevadar_id", "weekday", name="uq_sevadar_weekday"),
    )
    op.create_index(_INDEX, _TABLE, ["sevadar_id"])
