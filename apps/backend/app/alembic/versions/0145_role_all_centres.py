"""Add all-centres role grants.

A non-national grant with ``all_centres = 1`` has no centre and applies at every
active centre, including centres added later. Triggers refuse a row that sets
both ``all_centres`` and a centre. A downgrade refuses while any unrevoked
all-centres grant exists, because the older schema would read it as a grant
with no centre.

Revision ID: 0145_role_all_centres
Revises: 0144_attendance_permission_split
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0145_role_all_centres"
down_revision = "0144_attendance_permission_split"
branch_labels = None
depends_on = None

TRIGGERS = ("trg_role_all_centres_insert", "trg_role_all_centres_update")


def upgrade() -> None:
    # Plain ADD COLUMN: a batch rebuild would drop the existing triggers on this table.
    op.add_column(
        "user_centre_role",
        sa.Column("all_centres", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_all_centres_insert
        BEFORE INSERT ON user_centre_role
        WHEN NEW.all_centres = 1 AND NEW.centre_id IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'all_centres grant cannot name a centre'); END
        """
    )
    op.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_role_all_centres_update
        BEFORE UPDATE OF all_centres, centre_id ON user_centre_role
        WHEN NEW.all_centres = 1 AND NEW.centre_id IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'all_centres grant cannot name a centre'); END
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    in_use = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM user_centre_role WHERE all_centres = 1 AND revoked_at IS NULL"
        )
    ).scalar_one()
    if in_use:
        raise RuntimeError(
            "Cannot downgrade 0145: "
            f"{in_use} role assignment(s) are given at all centres. Revoke those "
            "assignments first, then run the downgrade again."
        )
    for name in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.drop_column("user_centre_role", "all_centres")
