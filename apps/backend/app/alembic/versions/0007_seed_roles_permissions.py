"""Seed Role, Permission and RolePermission rows.

Phase 2 (authorization) brings the already-modelled RBAC tables to life: the
five SIMS roles, the permission catalogue, and the role→permission matrix all
live in :mod:`app.models.role_enum` and are inserted here via the shared
:func:`app.services.auth.seed_rbac` helper (the same helper the test harness
uses, so seed and tests can never drift).

This is additive data only — no schema changes.

Revision ID: 0007_seed_roles_permissions
Revises: 0006_member_birth_occupation
Create Date: 2026-06-07
"""

from alembic import op

from app.models.role_enum import PERMISSIONS, ROLE_META, permission_id, role_id
from app.models.user import Permission, Role, RolePermission
from app.services.auth import seed_rbac

revision = "0007_seed_roles_permissions"
down_revision = "0006_member_birth_occupation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    seed_rbac(op.get_bind())


def downgrade() -> None:
    bind = op.get_bind()
    seeded_role_ids = [role_id(role) for role in ROLE_META]
    legacy_permission_codes = [
        code.replace("sangat.", "member.") for code in PERMISSIONS if code.startswith("sangat.")
    ]
    seeded_permission_ids = [
        permission_id(code) for code in (*PERMISSIONS.keys(), *legacy_permission_codes)
    ]

    bind.execute(
        RolePermission.__table__.delete().where(
            RolePermission.__table__.c.role_id.in_(seeded_role_ids)
        )
    )
    bind.execute(Role.__table__.delete().where(Role.__table__.c.id.in_(seeded_role_ids)))
    bind.execute(
        Permission.__table__.delete().where(Permission.__table__.c.id.in_(seeded_permission_ids))
    )
