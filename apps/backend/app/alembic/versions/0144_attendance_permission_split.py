"""Split attendance.write into qr, manual, import, edit and approve.

Every role that held attendance.write gets qr and manual. A role that also held
attendance.delete is an admin role and also gets import, edit and approve. A
downgrade grants attendance.write to every role that holds attendance.manual, and
refuses while any user holds the QR_CHECKIN role.

Revision ID: 0144_attendance_permission_split
Revises: 0143_canonical_card_id
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op

from app.core.time import utc_now
from app.models.role_enum import permission_id

revision = "0144_attendance_permission_split"
down_revision = "0143_canonical_card_id"
branch_labels = None
depends_on = None

QR_ROLE = "QR_CHECKIN"
QR_ROLE_LABEL = "QR check-in"
QR_ROLE_DESCRIPTION = "Check sevadars in and out by scanning their QR code. No other access."
OLD_CODE = "attendance.write"
OLD_DESCRIPTION = "Record and edit sevadar attendance"
BASE_CODES = ["attendance.qr", "attendance.manual"]
ADMIN_CODES = ["attendance.import", "attendance.edit", "attendance.approve"]
NEW_CODES = [*BASE_CODES, *ADMIN_CODES]
# Frozen here so this revision does not change when the live catalogue changes.
NEW_DESCRIPTIONS = {
    "attendance.qr": "Check sevadars in and out by scanning their QR code",
    "attendance.manual": "Record sevadar attendance by hand",
    "attendance.import": "Import attendance files and publish matched rows",
    "attendance.edit": "Correct existing attendance records",
    "attendance.approve": "Approve or reject manual attendance that needs review",
}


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


def _role_id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sims:role:{name}"))


def _insert_new_permissions(bind: sa.Connection) -> None:
    now = utc_now()
    for code, description in NEW_DESCRIPTIONS.items():
        bind.execute(
            sa.text(
                "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
                "SELECT :id, :code, 'attendance', :description, :now, :now "
                "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
            ),
            {"id": permission_id(code), "code": code, "description": description, "now": now},
        )


def _insert_qr_role(bind: sa.Connection) -> None:
    now = utc_now()
    bind.execute(
        sa.text(
            "INSERT INTO role (id, name, description, is_default, is_national, is_system, "
            "is_active, version, label, label_key, owner_centre_id, created_at, updated_at) "
            "SELECT :id, :name, :description, 0, 0, 1, 1, 1, :label, :label_key, NULL, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM role WHERE id = :id)"
        ),
        {
            "id": _role_id(QR_ROLE),
            "name": QR_ROLE,
            "description": QR_ROLE_DESCRIPTION,
            "label": QR_ROLE_LABEL,
            "label_key": QR_ROLE_LABEL.casefold(),
            "now": now,
        },
    )
    bind.execute(
        sa.text(
            "INSERT INTO role_permission (role_id, permission_id) "
            "SELECT :role_id, :permission_id WHERE NOT EXISTS ("
            "SELECT 1 FROM role_permission "
            "WHERE role_id = :role_id AND permission_id = :permission_id)"
        ),
        {"role_id": _role_id(QR_ROLE), "permission_id": permission_id("attendance.qr")},
    )


def _set_viewer_default(bind: sa.Connection, value: int) -> None:
    bind.execute(
        sa.text("UPDATE role SET is_default = :value WHERE id = :id"),
        {"value": value, "id": _role_id("VIEWER")},
    )


def upgrade() -> None:
    bind = op.get_bind()
    _insert_new_permissions(bind)
    _insert_qr_role(bind)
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
    _set_viewer_default(bind, 0)


def _refuse_if_qr_role_in_use(bind: sa.Connection) -> None:
    in_use = bind.execute(
        sa.text("SELECT COUNT(*) FROM user_centre_role WHERE role_id = :id"),
        {"id": _role_id(QR_ROLE)},
    ).scalar_one()
    if in_use:
        raise RuntimeError(
            f"Cannot downgrade 0144 because {in_use} QR check-in assignment(s) "
            "exist, including revoked history rows that the app cannot remove. "
            "Restore the database from the backup taken before the upgrade "
            "instead of downgrading."
        )


def downgrade() -> None:
    bind = op.get_bind()
    _refuse_if_qr_role_in_use(bind)
    now = utc_now()
    params = {"old_id": permission_id(OLD_CODE), "manual_id": permission_id("attendance.manual")}
    gaining = (
        "SELECT rp.role_id FROM role_permission rp WHERE rp.permission_id = :manual_id "
        "AND NOT EXISTS (SELECT 1 FROM role_permission x "
        "WHERE x.role_id = rp.role_id AND x.permission_id = :old_id)"
    )
    bind.execute(sa.text(f"UPDATE role SET version = version + 1 WHERE id IN ({gaining})"), params)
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
            f"INSERT INTO role_permission (role_id, permission_id) "
            f"SELECT g.role_id, :old_id FROM ({gaining}) g"
        ),
        params,
    )
    qr_role = {"id": _role_id(QR_ROLE)}
    bind.execute(sa.text("DELETE FROM role_permission WHERE role_id = :id"), qr_role)
    bind.execute(sa.text("DELETE FROM role WHERE id = :id"), qr_role)
    _delete_permissions(bind, NEW_CODES)
    _set_viewer_default(bind, 1)
