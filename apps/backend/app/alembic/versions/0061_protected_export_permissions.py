"""Seed protected export permissions introduced by Plan 16.

Revision ID: 0061_protected_export_permissions
Revises: 0060_auth_assurance_hardening
"""

from __future__ import annotations

from alembic import op

from app.services.auth import seed_permissions

revision = "0061_protected_export_permissions"
down_revision = "0060_auth_assurance_hardening"
branch_labels = None
depends_on = None

_PERMISSIONS = (
    "attendance.export",
    "rotation.export",
    "sangat_attendance.export",
)


def upgrade() -> None:
    seed_permissions(op.get_bind(), _PERMISSIONS)


def downgrade() -> None:
    # Permission rows are shared catalogue data. Keep them on downgrade so
    # existing role assignments are not deleted by a schema rollback.
    pass
