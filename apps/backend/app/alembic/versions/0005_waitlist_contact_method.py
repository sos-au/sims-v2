"""Add contact method to waitlist_contact_attempt and make outcome nullable.

A logged contact attempt now records HOW the member was contacted
(Call / SMS / Email / In person). The outcome is optional — a caller may
simply note what happened without classifying an explicit outcome.

Revision ID: 0005_waitlist_contact_method
Revises: 0004_families
Create Date: 2026-06-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_waitlist_contact_method"
down_revision = "0004_families"
branch_labels = None
depends_on = None


METHOD_ENUM = sa.Enum("CALL", "SMS", "EMAIL", "IN_PERSON", name="contactmethod")
OUTCOME_ENUM = sa.Enum(
    "NO_ANSWER", "LEFT_MESSAGE", "SPOKE", "DECLINED", "ACCEPTED", name="contactoutcome"
)


def upgrade() -> None:
    with op.batch_alter_table("waitlist_contact_attempt") as batch_op:
        batch_op.add_column(sa.Column("method", METHOD_ENUM, nullable=True))
        batch_op.alter_column("outcome", existing_type=OUTCOME_ENUM, nullable=True)


def downgrade() -> None:
    with op.batch_alter_table("waitlist_contact_attempt") as batch_op:
        batch_op.alter_column("outcome", existing_type=OUTCOME_ENUM, nullable=False)
        batch_op.drop_column("method")
