"""Allow one active-seva check-in rule per centre.

The rule type is a plain string, so the new value needs no column change. The
partial unique index keeps it to one row per centre, as the Tour rule has. A
downgrade refuses while any such rule exists, because the older code cannot read
the value.

Revision ID: 0147_check_in_active_seva_rule
Revises: 0146_manual_attendance_review
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0147_check_in_active_seva_rule"
down_revision = "0146_manual_attendance_review"
branch_labels = None
depends_on = None

INDEX = "uq_check_in_rule_active_seva"
PREDICATE = "rule_type = 'REQUIRED_ACTIVE_SEVA'"


def upgrade() -> None:
    op.create_index(
        INDEX,
        "check_in_rule",
        ["centre_id"],
        unique=True,
        sqlite_where=sa.text(PREDICATE),
        postgresql_where=sa.text(PREDICATE),
    )


def downgrade() -> None:
    bind = op.get_bind()
    count = bind.execute(
        sa.text("SELECT COUNT(*) FROM check_in_rule WHERE rule_type = 'REQUIRED_ACTIVE_SEVA'")
    ).scalar_one()
    if count:
        noun = "rule exists" if count == 1 else "rules exist"
        raise RuntimeError(
            f"Cannot downgrade 0147: {count} active seva check-in {noun}. The older "
            "schema cannot keep them. Delete those rules first, then run the downgrade "
            "again."
        )
    op.drop_index(INDEX, table_name="check_in_rule")
