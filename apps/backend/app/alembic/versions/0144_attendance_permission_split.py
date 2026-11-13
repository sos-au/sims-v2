"""Split attendance.write into qr, manual, import, edit and approve.

Every role that held attendance.write gets qr and manual. A role that also held
attendance.delete is an admin role and also gets import, edit and approve. A
downgrade grants attendance.write to every role that holds attendance.manual, and
refuses while any user holds the QR_CHECKIN role.

Revision ID: 0144_attendance_permission_split
Revises: 0143_canonical_card_id
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.role_enum import ROLE_META, Role, permission_id, role_id
from app.services.auth import seed_permissions

revision = "0144_attendance_permission_split"
down_revision = "0143_canonical_card_id"
branch_labels = None
depends_on = None

OLD_CODE = "attendance.write"
OLD_DESCRIPTION = "Record and edit sevadar attendance"
BASE_CODES = ["attendance.qr", "attendance.manual"]
ADMIN_CODES = ["attendance.import", "attendance.edit", "attendance.approve"]
NEW_CODES = [*BASE_CODES, *ADMIN_CODES]


def _copy_grants(bind: sa.Connection, to_codes: list[str], *, admin_only: bool) -> None:
    admin_filter = (
        "AND EXISTS (SELECT 1 FROM role_permission d "
        "WHERE d.role_id = rp.role_id AND d.permission_id = :delete_id) "
        if admin_only
        else ""
    )
    for to_code in to_codes:
        bind.execute(
            sa.text(
                "INSERT INTO role_permission (role_id, permission_id) "
                "SELECT rp.role_id, :to_id FROM role_permission rp "
                "WHERE rp.permission_id = :from_id " + admin_filter + "AND NOT EXISTS ("
                "SELECT 1 FROM role_permission x "
                "WHERE x.role_id = rp.role_id AND x.permission_id = :to_id)"
            ),
            {
                "from_id": permission_id(OLD_CODE),
                "to_id": permission_id(to_code),
                "delete_id": permission_id("attendance.delete"),
            },
        )


def _delete_permissions(bind: sa.Connection, codes: list[str]) -> None:
    ids = [permission_id(code) for code in codes]
    for table, column in (("role_permission", "permission_id"), ("permission", "id")):
        statement = sa.text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)
        )
        bind.execute(statement, {"ids": ids})


def _insert_qr_role(bind: sa.Connection) -> None:
    meta = ROLE_META[Role.QR_CHECKIN]
    now = utc_now()
    bind.execute(
        sa.text(
            "INSERT INTO role (id, name, description, is_default, is_national, is_system, "
            "is_active, version, label, label_key, owner_centre_id, created_at, updated_at) "
            "SELECT :id, :name, :description, 0, 0, 1, 1, 1, :label, :label_key, NULL, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM role WHERE id = :id)"
        ),
        {
            "id": role_id(Role.QR_CHECKIN),
            "name": Role.QR_CHECKIN.value,
            "description": meta["description"],
            "label": meta["label"],
            "label_key": meta["label"].strip().casefold(),
            "now": now,
        },
    )


def upgrade() -> None:
    bind = op.get_bind()
    # Seed only the new codes: seeding every code would restore grants an admin removed.
    _insert_qr_role(bind)
    seed_permissions(bind, NEW_CODES)
    # Roles that held the old code all gain grants, so all need a version bump.
    bind.execute(
        sa.text(
            "UPDATE role SET version = version + 1 WHERE id IN "
            "(SELECT role_id FROM role_permission WHERE permission_id = :old_id)"
        ),
        {"old_id": permission_id(OLD_CODE)},
    )
    _copy_grants(bind, BASE_CODES, admin_only=False)
    _copy_grants(bind, ADMIN_CODES, admin_only=True)
    _delete_permissions(bind, [OLD_CODE])
    bind.execute(
        sa.text("UPDATE role SET is_default = 0 WHERE id = :id"), {"id": role_id(Role.VIEWER)}
    )


def _refuse_if_qr_role_in_use(bind: sa.Connection) -> None:
    in_use = bind.execute(
        sa.text("SELECT COUNT(*) FROM user_centre_role WHERE role_id = :id"),
        {"id": role_id(Role.QR_CHECKIN)},
    ).scalar_one()
    if in_use:
        raise RuntimeError(
            "Cannot downgrade 0144: the QR check-in role is still given to "
            f"{in_use} user assignment(s). Remove those assignments first, "
            "then run the downgrade again."
        )


def downgrade() -> None:
    bind = op.get_bind()
    _refuse_if_qr_role_in_use(bind)
    now = utc_now()
    bind.execute(
        sa.text(
            "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
            "SELECT :id, :code, 'attendance', :description, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
        ),
        {
            "id": permission_id(OLD_CODE),
            "code": OLD_CODE,
            "description": OLD_DESCRIPTION,
            "now": now,
        },
    )
    bind.execute(
        sa.text(
            "INSERT INTO role_permission (role_id, permission_id) "
            "SELECT rp.role_id, :old_id FROM role_permission rp "
            "WHERE rp.permission_id = :manual_id AND NOT EXISTS ("
            "SELECT 1 FROM role_permission x "
            "WHERE x.role_id = rp.role_id AND x.permission_id = :old_id)"
        ),
        {"old_id": permission_id(OLD_CODE), "manual_id": permission_id("attendance.manual")},
    )
    qr_role = {"id": role_id(Role.QR_CHECKIN)}
    bind.execute(sa.text("DELETE FROM role_permission WHERE role_id = :id"), qr_role)
    bind.execute(sa.text("DELETE FROM role WHERE id = :id"), qr_role)
    _delete_permissions(bind, NEW_CODES)
    bind.execute(
        sa.text("UPDATE role SET is_default = 1 WHERE id = :id"), {"id": role_id(Role.VIEWER)}
    )
