"""Restore the seva updated_at triggers that 0141 dropped.

0141 rebuilt the seva table to widen the sevarole CHECK. SQLite drops a
table's triggers with the table, and 0141 recreated only the assignment and
centre-move guards, so seva lost the 0049 updated_at authority triggers.

Revision ID: 0142_restore_seva_triggers
Revises: 0141_seva_secondary_roles
"""

from __future__ import annotations

from importlib import import_module

from alembic import op

revision = "0142_restore_seva_triggers"
down_revision = "0141_seva_secondary_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    updated_at = import_module("app.alembic.versions.0049_updated_at_authority")
    op.execute(updated_at._sqlite_null_trigger("seva"))
    op.execute(updated_at._sqlite_trigger("seva", strict=True))


def downgrade() -> None:
    # 0141 never meant to drop these triggers; removing them again would let
    # seva rows keep stale or caller-supplied updated_at values.
    pass
