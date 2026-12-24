"""Seed todays_count.breakdown for the built-in admin roles.

The today's count cards are open to anyone on the centre network; only the
breakdown (slots, charts and table) needs a permission. The built-in National
admin and Centre admin roles receive it from the role matrix; other roles get it
only when an admin adds it to a custom role. Downgrade removes it from every role.
"""

from alembic import op
from sqlalchemy import text

from app.models.role_enum import permission_id
from app.services.auth import seed_permissions

revision = "0171_todays_count_permission"
down_revision = "0170_temporary_profile_permissions"
branch_labels = None
depends_on = None

CODE = "todays_count.breakdown"
CODE_ID = permission_id(CODE)


def _holders(bind) -> list[str]:
    return list(
        bind.execute(
            text("SELECT role_id FROM role_permission WHERE permission_id = :p"),
            {"p": CODE_ID},
        ).scalars()
    )


def _bump(bind, role_ids) -> None:
    for rid in sorted(set(role_ids)):
        bind.execute(text("UPDATE role SET version = version + 1 WHERE id = :id"), {"id": rid})


def upgrade() -> None:
    bind = op.get_bind()
    before = set(_holders(bind))
    seed_permissions(bind, [CODE])
    _bump(bind, set(_holders(bind)) - before)


def downgrade() -> None:
    bind = op.get_bind()
    losing = _holders(bind)
    bind.execute(text("DELETE FROM role_permission WHERE permission_id = :p"), {"p": CODE_ID})
    bind.execute(text("DELETE FROM permission WHERE id = :p"), {"p": CODE_ID})
    _bump(bind, losing)
