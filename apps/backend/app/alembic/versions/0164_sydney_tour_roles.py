"""Allow Sydney to plan the full operational role catalogue on EOI drafts."""

from contextlib import nullcontext

import sqlalchemy as sa
from alembic import op

revision = "0164_sydney_tour_roles"
down_revision = "0163_tour_review_comment"
branch_labels = None
depends_on = None

TABLE = "tour_eoi_allocation"
CHECK = "ck_tour_alloc_role"
STANDARD = ("SEVADAR", "HEAD_SEVADAR", "SECOND_INCHARGE")
# Frozen snapshot of SevaRole. The application restricts the choices by tour host.
ALL = STANDARD + (
    "RELIEF_SEVADAR",
    "ASSISTANT_SECRETARY",
    "TREASURER",
    "CONVENOR",
    "SECRETARY",
    "NATIONAL_TREASURER",
    "CHAIRMAN",
    "REPRESENTATIVE",
    "THIRD_INCHARGE",
    "SECONDARY",
    "SECONDARY_BEFORE",
    "SECONDARY_AFTER",
)


def _replace(roles: tuple[str, ...]) -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    if (
        sqlite
        and bind.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=:table LIMIT 1"),
            {"table": TABLE},
        ).first()
    ):
        # The stock table has no triggers; a SQLite rebuild would silently drop custom ones.
        raise RuntimeError("Review custom tour allocation triggers before migrating this table.")
    role = sa.column("role", sa.String(32))
    with bind.begin_nested() if sqlite else nullcontext():
        if (
            roles == STANDARD
            and bind.execute(
                sa.select(1)
                .select_from(sa.table(TABLE, role))
                .where(role.not_in(STANDARD))
                .limit(1)
            ).first()
        ):
            raise RuntimeError("Cannot downgrade while Sydney allocations use non-standard roles.")
        if sqlite:
            # 0159 added an inline CHECK: SQLite's DROP COLUMN in its downgrade
            # removes the inline check, but would fail on a table-level check.
            # Preserve that layout when rebuilding the table in either direction.
            definition = sa.Column(
                "role",
                sa.String(32),
                sa.CheckConstraint(
                    "role IN (" + ", ".join(f"'{item}'" for item in roles) + ")", name=CHECK
                ),
                nullable=False,
                server_default="SEVADAR",
            )
            with op.batch_alter_table(TABLE, reflect_args=(definition,)) as batch:
                batch.drop_constraint(CHECK, type_="check")
        else:
            with op.batch_alter_table(TABLE) as batch:
                batch.drop_constraint(CHECK, type_="check")
                batch.create_check_constraint(CHECK, role.in_(roles))


def upgrade() -> None:
    _replace(ALL)


def downgrade() -> None:
    _replace(STANDARD)
