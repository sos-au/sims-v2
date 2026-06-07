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

from alembic import op

revision = "0006_member_birth_occupation"
down_revision = "0005_waitlist_contact_method"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE member ADD COLUMN birth_year SMALLINT NULL AFTER title"
    )
    op.execute(
        "ALTER TABLE member ADD COLUMN current_occupation VARCHAR(100) NULL "
        "AFTER birth_year"
    )

    # Backfill from sevadar (member is now the source of truth).
    op.execute(
        "UPDATE member m JOIN sevadar s ON s.member_id = m.id "
        "SET m.birth_year = s.birth_year "
        "WHERE s.birth_year IS NOT NULL AND s.deleted_at IS NULL"
    )
    op.execute(
        "UPDATE member m JOIN sevadar s ON s.member_id = m.id "
        "SET m.current_occupation = s.current_occupation "
        "WHERE s.current_occupation IS NOT NULL AND s.current_occupation <> '' "
        "AND s.deleted_at IS NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE member DROP COLUMN current_occupation")
    op.execute("ALTER TABLE member DROP COLUMN birth_year")
