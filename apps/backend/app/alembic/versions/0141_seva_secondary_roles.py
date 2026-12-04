"""Add tour secondary roles to seva.role (sevarole).

Revision ID: 0141_seva_secondary_roles
Revises: 0140_comms_management
"""

from __future__ import annotations

from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0141_seva_secondary_roles"
down_revision = "0140_comms_management"
branch_labels = None
depends_on = None

_OLD_ROLES = (
    "SEVADAR",
    "HEAD_SEVADAR",
    "SECOND_INCHARGE",
    "RELIEF_SEVADAR",
    "ASSISTANT_SECRETARY",
    "TREASURER",
    "CONVENOR",
    "SECRETARY",
    "NATIONAL_TREASURER",
    "CHAIRMAN",
    "REPRESENTATIVE",
    "THIRD_INCHARGE",
)
_NEW_ROLES = (
    *_OLD_ROLES,
    "SECONDARY",
    "SECONDARY_BEFORE",
    "SECONDARY_AFTER",
)
_ADDED = ("SECONDARY", "SECONDARY_BEFORE", "SECONDARY_AFTER")

OLD_SEVA_ROLE = sa.Enum(*_OLD_ROLES, name="sevarole", create_constraint=True)
NEW_SEVA_ROLE = sa.Enum(*_NEW_ROLES, name="sevarole", create_constraint=True)


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        # ADD VALUE is not transactional on older Postgres; alembic runs each
        # statement on the live connection. Values are append-only.
        for value in _ADDED:
            op.execute(sa.text(f"ALTER TYPE sevarole ADD VALUE '{value}'"))
        return

    if dialect != "sqlite":
        raise RuntimeError(f"sevarole expansion is not implemented for {dialect}")

    # SQLite stores sevarole as a CHECK constraint; recreate the column. Drop
    # seva-referencing triggers first so the copy-and-move rename succeeds.
    live = import_module("app.alembic.versions.0136_live_seva_centre_move_guards")
    origin = live._origin()
    live._drop(bind, live._ALL_GUARDS)
    with op.batch_alter_table("seva", recreate="always") as batch:
        batch.alter_column(
            "role",
            existing_type=OLD_SEVA_ROLE,
            type_=NEW_SEVA_ROLE,
            existing_nullable=False,
            server_default="SEVADAR",
        )
    origin._create_sqlite_triggers()
    live._drop(bind, live._MOVE_GUARDS)
    live._create_sqlite_move_guards()


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        # Postgres cannot drop enum values safely; reject rather than leave orphans.
        raise NotImplementedError(
            "Downgrade of sevarole secondary values is not supported on PostgreSQL"
        )

    if dialect != "sqlite":
        raise RuntimeError(f"sevarole expansion is not implemented for {dialect}")

    live = import_module("app.alembic.versions.0136_live_seva_centre_move_guards")
    origin = live._origin()
    # Map secondary roles back to SEVADAR before shrinking the CHECK.
    op.execute(
        sa.text(
            "UPDATE seva SET role = 'SEVADAR' "
            "WHERE role IN ('SECONDARY', 'SECONDARY_BEFORE', 'SECONDARY_AFTER')"
        )
    )
    live._drop(bind, live._ALL_GUARDS)
    with op.batch_alter_table("seva", recreate="always") as batch:
        batch.alter_column(
            "role",
            existing_type=NEW_SEVA_ROLE,
            type_=OLD_SEVA_ROLE,
            existing_nullable=False,
            server_default="SEVADAR",
        )
    origin._create_sqlite_triggers()
    live._drop(bind, live._MOVE_GUARDS)
    live._create_sqlite_move_guards()
