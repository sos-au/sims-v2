"""Seed permissions for the split Induction / Certificate compliance reports.

The combined "compliance" report (reports.compliance.read/.export) is split
into two independent reports in the UI — Induction Compliance Report and
Certificate Compliance Report — each with its own permissions, following the
same read/export-per-report pattern as reports.seva.*, reports.attendance.*
and reports.allocation.*. The old reports.compliance.* permissions are left
in place (still used by the dashboard's compliance summary widget).

Revision ID: 0097_induction_certificate_report_permissions
Revises: 0096_coordinator_centre_read
"""

from __future__ import annotations

from alembic import op

from app.models.role_enum import permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0097_induction_certificate_report_permissions"
down_revision = "0096_coordinator_centre_read"
branch_labels = None
depends_on = None


REPORT_PERMISSIONS = [
    "reports.induction.read",
    "reports.induction.export",
    "reports.certificate.read",
    "reports.certificate.export",
]


def upgrade() -> None:
    seed_permissions(op.get_bind(), REPORT_PERMISSIONS)


def downgrade() -> None:
    bind = op.get_bind()
    permission_ids = [permission_id(code) for code in REPORT_PERMISSIONS]
    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(permission_ids)))
