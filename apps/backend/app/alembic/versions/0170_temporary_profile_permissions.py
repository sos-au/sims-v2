"""Move temporary profiles to temporary_profile permissions and remove attendance.import.

``attendance.import`` gated only temporary profiles after the import moved to its own
``attendance_import.*`` codes. Temporary profiles get ``temporary_profile.read``,
``.write`` and ``.manual``; the built-in admin roles receive them from the role
matrix, and no other role does, whatever it held before. Downgrade gives
``attendance.import`` back to the two built-in admin roles only: custom roles that
held it before the upgrade do not get it back.
"""

from alembic import op
from sqlalchemy import text

from app.models.role_enum import Role, permission_id, role_id
from app.services.auth import seed_permissions

revision = "0170_temporary_profile_permissions"
down_revision = "0169_prashad_reports"
branch_labels = None
depends_on = None

NEW = ("temporary_profile.read", "temporary_profile.write", "temporary_profile.manual")
OLD = "attendance.import"
OLD_ID = permission_id(OLD)
# A literal, not PERMISSIONS: today's catalogue does not hold the code.
OLD_DESCRIPTION = "Import attendance files and publish matched rows"
ADMINS = (role_id(Role.CENTRE_ADMIN), role_id(Role.NATIONAL_ADMIN))


def _bump(bind, role_ids) -> None:
    for rid in sorted(set(role_ids)):
        bind.execute(text("UPDATE role SET version = version + 1 WHERE id = :id"), {"id": rid})


def _holders(bind, permission: str) -> list[str]:
    return list(
        bind.execute(
            text("SELECT role_id FROM role_permission WHERE permission_id = :p"),
            {"p": permission},
        ).scalars()
    )


def upgrade() -> None:
    bind = op.get_bind()
    seed_permissions(bind, NEW)
    losing = _holders(bind, OLD_ID)
    bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": OLD_ID})
    bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": OLD_ID})
    _bump(bind, losing)


def downgrade() -> None:
    bind = op.get_bind()
    new_ids = [permission_id(code) for code in NEW]
    changed: list[str] = []
    for pid in new_ids:
        changed += _holders(bind, pid)
        bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": pid})
        bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": pid})
    bind.execute(
        text(
            "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
            "SELECT :id, :code, 'attendance', :d, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
            "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
        ),
        {"id": OLD_ID, "code": OLD, "d": OLD_DESCRIPTION},
    )
    existing = set(bind.execute(text("SELECT id FROM role")).scalars())
    holding = set(_holders(bind, OLD_ID))
    for rid in ADMINS:
        if rid in existing and rid not in holding:
            bind.execute(
                text("INSERT INTO role_permission (role_id, permission_id) VALUES (:r, :p)"),
                {"r": rid, "p": OLD_ID},
            )
            changed.append(rid)
    _bump(bind, changed)
