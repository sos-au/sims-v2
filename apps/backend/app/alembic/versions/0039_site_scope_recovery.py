"""Repair SQLite site-scope provenance after interrupted upgrades.

Revision ID: 0039_site_scope_recovery
Revises: 0038_headshot_derivatives
"""

import sqlalchemy as sa
from alembic import op

revision = "0039_site_scope_recovery"
down_revision = "0038_headshot_derivatives"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return

    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_insert "
        "BEFORE INSERT ON centre WHEN NEW.parent_centre_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.parent_centre_id) "
        "BEGIN SELECT RAISE(ABORT, 'invalid parent centre'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_update "
        "BEFORE UPDATE OF parent_centre_id ON centre "
        "WHEN NEW.parent_centre_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM centre WHERE id = NEW.parent_centre_id) "
        "BEGIN SELECT RAISE(ABORT, 'invalid parent centre'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_centre_parent_delete "
        "BEFORE DELETE ON centre WHEN EXISTS "
        "(SELECT 1 FROM centre WHERE parent_centre_id = OLD.id) "
        "BEGIN SELECT RAISE(ABORT, 'centre has satellites'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_insert "
        "BEFORE INSERT ON user_centre_role WHEN NEW.revoked_by IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by) "
        "BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_update "
        "BEFORE UPDATE OF revoked_by ON user_centre_role "
        "WHEN NEW.revoked_by IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM user WHERE id = NEW.revoked_by) "
        "BEGIN SELECT RAISE(ABORT, 'invalid revoked user'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_revoked_by_delete "
        "BEFORE DELETE ON user WHEN EXISTS "
        "(SELECT 1 FROM user_centre_role WHERE revoked_by = OLD.id) "
        "BEGIN SELECT RAISE(ABORT, 'user is referenced by role history'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_defaults "
        "AFTER INSERT ON user_centre_role "
        "WHEN NEW.valid_from IS NULL OR NEW.valid_from = '1970-01-01 00:00:00' "
        "OR NEW.grant_source IS NULL BEGIN UPDATE user_centre_role SET "
        "valid_from = CASE WHEN valid_from IS NULL OR valid_from = "
        "'1970-01-01 00:00:00' THEN CURRENT_TIMESTAMP ELSE valid_from END, "
        "grant_source = COALESCE(grant_source, 'ADMIN') WHERE id = NEW.id; END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_valid_from_update "
        "BEFORE UPDATE OF valid_from ON user_centre_role "
        "WHEN NEW.valid_from IS NULL BEGIN SELECT RAISE(ABORT, "
        "'valid_from cannot be NULL'); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS trg_role_grant_source_update "
        "BEFORE UPDATE OF grant_source ON user_centre_role "
        "WHEN NEW.grant_source IS NULL BEGIN SELECT RAISE(ABORT, "
        "'grant_source cannot be NULL'); END"
    )
    bind.execute(
        sa.text(
            "UPDATE user_centre_role SET valid_from = CURRENT_TIMESTAMP "
            "WHERE valid_from IS NULL OR valid_from = '1970-01-01 00:00:00'"
        )
    )
    bind.execute(
        sa.text("UPDATE user_centre_role SET grant_source = 'ADMIN' WHERE grant_source IS NULL")
    )


def downgrade() -> None:
    # Keep safeguards created by 0036 when rolling back this forward repair.
    pass
