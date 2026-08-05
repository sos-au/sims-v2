"""Add certificate_type.code + compliance report permissions.

Revision ID: 0065_compliance_report
Revises: 0064_family_owned_address
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.models.role_enum import PERMISSIONS, permission_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0065_compliance_report"
down_revision = "0064_family_owned_address"
branch_labels = None
depends_on = None

COMPLIANCE_PERMS = [c for c in PERMISSIONS if c.startswith("reports.compliance.")]


def upgrade() -> None:
    op.add_column(
        "certificate_type",
        sa.Column("code", sa.String(length=32), nullable=True),
    )
    op.create_index(
        "ix_certificate_type_code",
        "certificate_type",
        ["code"],
    )
    # Stable WWCC code for Spec 14 matching; enable expiry + report flags.
    op.execute(
        sa.text(
            """
            UPDATE certificate_type
            SET code = 'WWCC',
                requires_expiry = 1,
                show_on_report = 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE LOWER(name) LIKE '%working with children%'
              AND (code IS NULL OR TRIM(code) = '')
            """
        )
    )
    seed_permissions(op.get_bind(), COMPLIANCE_PERMS)


def downgrade() -> None:
    bind = op.get_bind()
    pids = [permission_id(code) for code in COMPLIANCE_PERMS]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(pids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(pids)))
    op.drop_index("ix_certificate_type_code", table_name="certificate_type")
    op.drop_column("certificate_type", "code")
