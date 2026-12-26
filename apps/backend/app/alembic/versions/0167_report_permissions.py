"""Split dashboard and custom report permissions into read / write / delete (+ export).

``reports.dashboard.read`` / ``write`` covered dashboards, saved queries and raw SQL.
Dashboards keep those two codes and gain ``delete``; custom reports (saved queries)
get their own ``read`` / ``write`` / ``delete`` / ``export``. Existing roles keep what
they could already do, except that writing or deleting report SQL is national only
(it runs over the whole database) and the built-in viewer roles do not pick up
``custom_report.read`` automatically. ``custom_report.export`` is granted to nobody.
"""

from alembic import op
from sqlalchemy import text

from app.models.role_enum import PERMISSIONS, Role, permission_id, role_id
from app.models.user import Permission, RolePermission
from app.services.auth import seed_permissions

revision = "0167_report_permissions"
down_revision = "0166_dashboard_tabs"
branch_labels = None
depends_on = None

NEW = (
    "reports.dashboard.delete",
    "reports.custom_report.read",
    "reports.custom_report.write",
    "reports.custom_report.delete",
    "reports.custom_report.export",
)
DASH_READ = permission_id("reports.dashboard.read")
DASH_WRITE = permission_id("reports.dashboard.write")
DASH_DELETE = permission_id("reports.dashboard.delete")
REPORT_READ = permission_id("reports.custom_report.read")
REPORT_WRITE = permission_id("reports.custom_report.write")
REPORT_DELETE = permission_id("reports.custom_report.delete")
VIEWERS = (role_id(Role.VIEWER), role_id(Role.NATIONAL_VIEWER))


def _grant(bind, *, new: str, holding: str, national_only: bool = False, skip=()) -> None:
    """Give ``new`` to every role holding ``holding``; returns after bumping their version."""

    where = [
        "rp.permission_id = :holding",
        "NOT EXISTS (SELECT 1 FROM role_permission x "
        "WHERE x.role_id = rp.role_id AND x.permission_id = :new)",
    ]
    params: dict[str, object] = {"holding": holding, "new": new}
    if national_only:
        where.append("r.is_national = 1")
    for i, role in enumerate(skip):
        where.append(f"rp.role_id <> :skip{i}")
        params[f"skip{i}"] = role
    sql = (
        "SELECT rp.role_id FROM role_permission rp JOIN role r ON r.id = rp.role_id WHERE "
        + " AND ".join(where)
    )
    role_ids = [row[0] for row in bind.execute(text(sql), params)]
    for rid in role_ids:
        bind.execute(
            RolePermission.__table__.insert().values(role_id=rid, permission_id=new),
        )
        bind.execute(text("UPDATE role SET version = version + 1 WHERE id = :id"), {"id": rid})


def upgrade() -> None:
    bind = op.get_bind()
    seed_permissions(bind, NEW)
    _grant(bind, new=DASH_DELETE, holding=DASH_WRITE)
    _grant(bind, new=REPORT_WRITE, holding=DASH_WRITE, national_only=True)
    _grant(bind, new=REPORT_DELETE, holding=DASH_WRITE, national_only=True)
    _grant(bind, new=REPORT_READ, holding=DASH_READ, skip=VIEWERS)
    # Descriptions of the two codes whose meaning narrowed.
    for code in ("reports.dashboard.read", "reports.dashboard.write"):
        bind.execute(
            text("UPDATE permission SET description = :d WHERE id = :id"),
            {"d": PERMISSIONS[code], "id": permission_id(code)},
        )


def downgrade() -> None:
    bind = op.get_bind()
    ids = [permission_id(code) for code in NEW]
    bind.execute(
        RolePermission.__table__.delete().where(RolePermission.__table__.c.permission_id.in_(ids))
    )
    bind.execute(Permission.__table__.delete().where(Permission.__table__.c.id.in_(ids)))
