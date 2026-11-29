"""Seed the centre-scoped Tour coordinator without changing existing assignments."""

from alembic import op
from sqlalchemy import text

from app.core.time import utc_now
from app.models.role_enum import Role, permission_id, role_id

revision = "0157_tour_coordinator"
down_revision = "0156_tour_feed_settings"
branch_labels = None
depends_on = None

COORDINATOR = role_id(Role.TOUR_COORDINATOR)
ADMIN = role_id(Role.NATIONAL_ADMIN)
READ = permission_id("tour_eoi.read")
ALLOCATE = permission_id("tour_eoi.allocate")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        text("SELECT id FROM role WHERE label_key = 'tour coordinator' AND id <> :id"),
        {"id": COORDINATOR},
    ).first():
        raise RuntimeError("Rename the existing custom role labelled 'Tour coordinator' and retry.")
    # A fresh install's live catalogue seed may have populated these rows already.
    bind.execute(
        text(
            "INSERT INTO role (id, name, description, is_default, is_national, is_system, "
            "is_active, version, label, label_key, owner_centre_id, created_at, updated_at) "
            "SELECT :id, 'TOUR_COORDINATOR', :description, 0, 0, 1, 1, 1, "
            "'Tour coordinator', 'tour coordinator', NULL, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM role WHERE id = :id)"
        ),
        {
            "id": COORDINATOR,
            "description": "View tour EOIs and plan allocations for assigned host centres.",
            "now": utc_now(),
        },
    )
    bind.execute(
        text(
            "INSERT INTO permission (id, code, module, description, created_at, updated_at) "
            "SELECT :id, 'tour_eoi.allocate', 'tour_eoi', :description, :now, :now "
            "WHERE NOT EXISTS (SELECT 1 FROM permission WHERE id = :id)"
        ),
        {
            "id": ALLOCATE,
            "description": "Plan tour EOI allocations for a host centre",
            "now": utc_now(),
        },
    )
    bind.execute(
        text(
            "UPDATE role SET version = version + 1 WHERE id = :admin AND NOT EXISTS "
            "(SELECT 1 FROM role_permission WHERE role_id = :admin AND permission_id = :permission)"
        ),
        {"admin": ADMIN, "permission": ALLOCATE},
    )
    for role, permission in ((COORDINATOR, READ), (COORDINATOR, ALLOCATE), (ADMIN, ALLOCATE)):
        bind.execute(
            text(
                "INSERT INTO role_permission (role_id, permission_id) SELECT :role, :permission "
                "WHERE NOT EXISTS (SELECT 1 FROM role_permission "
                "WHERE role_id = :role AND permission_id = :permission)"
            ),
            {"role": role, "permission": permission},
        )


def downgrade() -> None:
    bind = op.get_bind()
    params = {"role": COORDINATOR, "admin": ADMIN, "permission": ALLOCATE}
    if (
        bind.execute(
            text("SELECT 1 FROM user_centre_role WHERE role_id = :role LIMIT 1"), params
        ).first()
        or bind.execute(
            text(
                "SELECT 1 FROM role_permission WHERE permission_id = :permission "
                "AND role_id NOT IN (:role, :admin) LIMIT 1"
            ),
            params,
        ).first()
    ):
        raise RuntimeError(
            "Cannot downgrade while Tour coordinator assignment history or custom allocation "
            "grants exist. Restore a pre-upgrade backup to preserve them."
        )
    bind.execute(
        text(
            "UPDATE role SET version = version + 1 WHERE id = :admin AND EXISTS "
            "(SELECT 1 FROM role_permission WHERE role_id = :admin AND permission_id = :permission)"
        ),
        params,
    )
    bind.execute(
        text("DELETE FROM role_permission WHERE role_id = :role OR permission_id = :permission"),
        params,
    )
    bind.execute(text("DELETE FROM role WHERE id = :role"), params)
    bind.execute(text("DELETE FROM permission WHERE id = :permission"), params)
