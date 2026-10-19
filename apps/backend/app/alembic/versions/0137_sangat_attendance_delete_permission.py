"""Seed sangat_attendance.delete and grant it to roles that include it.

Revision ID: 0137_sangat_attendance_delete_permission
Revises: 0136_live_seva_centre_move_guards
"""

from __future__ import annotations

from app.services.auth import seed_permissions

revision = "0137_sangat_attendance_delete_permission"
down_revision = "0136_live_seva_centre_move_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from alembic import op

    seed_permissions(op.get_bind(), ["sangat_attendance.delete"])


def downgrade() -> None:
    # Permission rows are additive catalogue entries; leave them in place.
    pass
