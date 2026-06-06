"""Add contact method to waitlist_contact_attempt and make outcome nullable.

A logged contact attempt now records HOW the member was contacted
(Call / SMS / Email / In person). The outcome is optional — a caller may
simply note what happened without classifying an explicit outcome.

Revision ID: 0005_waitlist_contact_method
Revises: 0004_families
Create Date: 2026-06-07
"""

from alembic import op

revision = "0005_waitlist_contact_method"
down_revision = "0004_families"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # New: method column (Call / SMS / Email / In person), nullable.
    op.execute(
        "ALTER TABLE waitlist_contact_attempt "
        "ADD COLUMN method ENUM('CALL','SMS','EMAIL','IN_PERSON') NULL AFTER attempted_by"
    )
    # Make the existing outcome enum nullable — outcome is now optional.
    op.execute(
        "ALTER TABLE waitlist_contact_attempt "
        "MODIFY outcome ENUM('NO_ANSWER','LEFT_MESSAGE','SPOKE','DECLINED','ACCEPTED') NULL"
    )


def downgrade() -> None:
    # Restore outcome to NOT NULL (rows without an outcome would block this on a
    # populated table — acceptable for a dev/local rollback).
    op.execute(
        "ALTER TABLE waitlist_contact_attempt "
        "MODIFY outcome ENUM('NO_ANSWER','LEFT_MESSAGE','SPOKE','DECLINED','ACCEPTED') NOT NULL"
    )
    op.execute("ALTER TABLE waitlist_contact_attempt DROP COLUMN method")
