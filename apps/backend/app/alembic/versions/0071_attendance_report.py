"""Seed sevadar attendance report permissions (Spec 10 RPT-01).

Revision ID: 0071_attendance_report
Revises: 0070_audit_and_paper_merge
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0071_attendance_report"
down_revision = "0070_audit_and_paper_merge"
branch_labels = None
depends_on = None

ATTENDANCE_REPORT_PERMS = [c for c in PERMISSIONS if c.startswith("reports.attendance.")]


def upgrade() -> None:
    seed_permissions(op.get_bind(), ATTENDANCE_REPORT_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in ATTENDANCE_REPORT_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
