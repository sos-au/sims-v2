"""Allow a further rotation cycle once the previous one is finished."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0115_rotation_cycle_open_uniqueness"
down_revision = "0114_merge_certificate_and_role_heads"
branch_labels = None
depends_on = None

OLD_CONSTRAINT = "uq_rotation_cycle"
INDEX = "uq_rotation_cycle_open"
COLUMNS = ["centre_id", "category_area_id", "cycle_year"]
PREDICATE = "status IN ('DRAFT', 'IN_REVIEW')"


def _set_sqlite_foreign_keys(enabled: bool) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def upgrade() -> None:
    # rotation_proposal references rotation_cycle; SQLite drops and recreates the
    # table to remove a named UNIQUE constraint, so relax FK enforcement first.
    _set_sqlite_foreign_keys(False)
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    duplicate = bind.execute(
        sa.text(
            "SELECT centre_id, category_area_id, cycle_year, COUNT(*) AS row_count "
            f"FROM rotation_cycle WHERE {PREDICATE} "
            "GROUP BY centre_id, category_area_id, cycle_year "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce one open rotation cycle per centre/category/year: "
            f"centre_id={duplicate.centre_id} "
            f"category_area_id={duplicate.category_area_id} "
            f"cycle_year={duplicate.cycle_year} count={duplicate.row_count}"
        )

    if is_sqlite:
        with op.batch_alter_table("rotation_cycle", recreate="always") as batch_op:
            batch_op.drop_constraint(OLD_CONSTRAINT, type_="unique")
    else:
        op.drop_constraint(OLD_CONSTRAINT, "rotation_cycle", type_="unique")

    if bind.dialect.name == "mysql":
        # MySQL has no partial indexes; key off a generated column that is NULL
        # for finished cycles so they fall outside the unique index.
        op.add_column(
            "rotation_cycle",
            sa.Column(
                "open_cycle_key",
                sa.String(120),
                sa.Computed(
                    "CASE WHEN status IN ('DRAFT', 'IN_REVIEW') "
                    "THEN CONCAT(centre_id, ':', category_area_id, ':', cycle_year) "
                    "ELSE NULL END",
                    persisted=True,
                ),
                nullable=True,
            ),
        )
        op.create_index(INDEX, "rotation_cycle", ["open_cycle_key"], unique=True)
        return

    op.create_index(
        INDEX,
        "rotation_cycle",
        COLUMNS,
        unique=True,
        sqlite_where=sa.text(PREDICATE),
        postgresql_where=sa.text(PREDICATE),
    )


def downgrade() -> None:
    _set_sqlite_foreign_keys(False)
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    duplicate = bind.execute(
        sa.text(
            "SELECT centre_id, category_area_id, cycle_year, COUNT(*) AS row_count "
            "FROM rotation_cycle "
            "GROUP BY centre_id, category_area_id, cycle_year "
            "HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot restore one rotation cycle per centre/category/year: "
            f"centre_id={duplicate.centre_id} "
            f"category_area_id={duplicate.category_area_id} "
            f"cycle_year={duplicate.cycle_year} count={duplicate.row_count}"
        )

    op.drop_index(INDEX, table_name="rotation_cycle")
    if bind.dialect.name == "mysql":
        op.drop_column("rotation_cycle", "open_cycle_key")

    if is_sqlite:
        with op.batch_alter_table("rotation_cycle", recreate="always") as batch_op:
            batch_op.create_unique_constraint(OLD_CONSTRAINT, COLUMNS)
    else:
        op.create_unique_constraint(OLD_CONSTRAINT, "rotation_cycle", COLUMNS)
