"""Move person-level birth_year + current_occupation onto member.

These two are facts about the *person*, not the seva programme, yet they
previously lived only on ``sevadar`` — leaving a waitlisted sangat member
who is not yet a sevadar with nowhere to record them. They now live on
``member`` (the single home for person data); ``sevadar`` reads/writes are
rerouted to member in the API, and the legacy ``sevadar`` columns are kept
for now (frozen) and dropped in a later cleanup.

Existing data is backfilled sevadar -> member so the ~2,383 sevadars that
already carry these values stay consistent.

Revision ID: 0006_member_birth_occupation
Revises: 0005_waitlist_contact_method
Create Date: 2026-06-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_member_birth_occupation"
down_revision = "0005_waitlist_contact_method"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("member", sa.Column("birth_year", sa.SmallInteger(), nullable=True))
    op.add_column("member", sa.Column("current_occupation", sa.String(100), nullable=True))

    # Backfill from sevadar (member is now the source of truth).
    op.execute(
        "UPDATE member SET birth_year = ("
        "SELECT s.birth_year FROM sevadar s WHERE s.member_id = member.id "
        "AND s.birth_year IS NOT NULL AND s.deleted_at IS NULL LIMIT 1"
        ") WHERE EXISTS ("
        "SELECT 1 FROM sevadar s WHERE s.member_id = member.id "
        "AND s.birth_year IS NOT NULL AND s.deleted_at IS NULL"
        ")"
    )
    op.execute(
        "UPDATE member SET current_occupation = ("
        "SELECT s.current_occupation FROM sevadar s WHERE s.member_id = member.id "
        "AND s.current_occupation IS NOT NULL AND s.current_occupation <> '' "
        "AND s.deleted_at IS NULL LIMIT 1"
        ") WHERE EXISTS ("
        "SELECT 1 FROM sevadar s WHERE s.member_id = member.id "
        "AND s.current_occupation IS NOT NULL AND s.current_occupation <> '' "
        "AND s.deleted_at IS NULL"
        ")"
    )


def downgrade() -> None:
    op.drop_column("member", "current_occupation")
    op.drop_column("member", "birth_year")
