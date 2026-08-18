"""Version centre topology changes for cache and audit consumers."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


def _has_column(bind, table: str, column: str) -> bool:
    return any(item["name"] == column for item in sa.inspect(bind).get_columns(table))


revision = "0102_centre_topology_version"
down_revision = "0101_sevadar_photo_pointer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "centre", "topology_version"):
        op.add_column(
            "centre",
            sa.Column("topology_version", sa.Integer(), nullable=False, server_default="1"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_column(bind, "centre", "topology_version"):
        op.drop_column("centre", "topology_version")
