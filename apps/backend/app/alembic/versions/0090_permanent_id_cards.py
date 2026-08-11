"""Make physical ID cards permanent.

Revision ID: 0090_permanent_id_cards
Revises: 0089_legacy_configuration_codes
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0090_permanent_id_cards"
down_revision = "0089_legacy_configuration_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("UPDATE id_card SET status = 'REVOKED' WHERE status = 'EXPIRED'"))
    if connection.dialect.name == "sqlite":
        # SQLite rejects DROP of id_card while child FKs exist, and PRAGMA
        # foreign_keys cannot change inside an Alembic transaction.
        with op.get_context().autocommit_block():
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            with op.batch_alter_table("id_card", recreate="always") as batch_op:
                batch_op.drop_index("ix_id_card_expires_at")
                batch_op.drop_column("expires_at")
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
        return
    with op.batch_alter_table("id_card", recreate="always") as batch_op:
        batch_op.drop_index("ix_id_card_expires_at")
        batch_op.drop_column("expires_at")


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        with op.get_context().autocommit_block():
            connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
            with op.batch_alter_table("id_card", recreate="always") as batch_op:
                batch_op.add_column(sa.Column("expires_at", sa.Date(), nullable=True))
                batch_op.create_index("ix_id_card_expires_at", ["expires_at"])
            connection.exec_driver_sql("PRAGMA foreign_keys = ON")
        return
    with op.batch_alter_table("id_card", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("expires_at", sa.Date(), nullable=True))
        batch_op.create_index("ix_id_card_expires_at", ["expires_at"])
