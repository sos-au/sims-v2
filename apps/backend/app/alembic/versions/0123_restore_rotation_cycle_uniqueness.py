"""Restore the global rotation-cycle uniqueness after the reverted 0115 change."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0123_restore_rotation_cycle_uniqueness"
down_revision = "0122_merge_rotation_and_canonical_heads"
branch_labels = None
depends_on = None

OLD_CONSTRAINT = "uq_rotation_cycle"
INDEX = "uq_rotation_cycle_open"
COLUMNS = ["centre_id", "category_area_id", "cycle_year"]
PREDICATE = "status IN ('DRAFT', 'IN_REVIEW')"


def _find_duplicate(bind, where: str | None = None):
    statement = (
        "SELECT centre_id, category_area_id, cycle_year, COUNT(*) AS row_count FROM rotation_cycle"
    )
    if where is not None:
        statement += f" WHERE {where}"
    statement += " GROUP BY centre_id, category_area_id, cycle_year HAVING COUNT(*) > 1 LIMIT 1"
    return bind.execute(sa.text(statement)).mappings().first()


def _raise_duplicate(message: str, duplicate) -> None:
    raise RuntimeError(
        f"{message}: centre_id={duplicate['centre_id']} "
        f"category_area_id={duplicate['category_area_id']} "
        f"cycle_year={duplicate['cycle_year']} count={duplicate['row_count']}"
    )


def _set_sqlite_foreign_keys(bind, enabled: bool) -> None:
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if enabled else 'OFF'}")


def upgrade() -> None:
    bind = op.get_bind()
    duplicate = _find_duplicate(bind)
    if duplicate is not None:
        _raise_duplicate("Cannot restore one rotation cycle per centre/category/year", duplicate)

    is_sqlite = bind.dialect.name == "sqlite"
    foreign_keys_enabled = (
        bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar()) if is_sqlite else None
    )
    if is_sqlite:
        _set_sqlite_foreign_keys(bind, False)
    try:
        op.drop_index(INDEX, table_name="rotation_cycle")
        if bind.dialect.name == "mysql":
            op.drop_column("rotation_cycle", "open_cycle_key")

        if is_sqlite:
            with op.batch_alter_table("rotation_cycle", recreate="always") as batch_op:
                batch_op.create_unique_constraint(OLD_CONSTRAINT, COLUMNS)
        else:
            op.create_unique_constraint(OLD_CONSTRAINT, "rotation_cycle", COLUMNS)
    finally:
        if is_sqlite:
            _set_sqlite_foreign_keys(bind, bool(foreign_keys_enabled))


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = _find_duplicate(bind, PREDICATE)
    if duplicate is not None:
        _raise_duplicate(
            "Cannot restore one open rotation cycle per centre/category/year", duplicate
        )

    is_sqlite = bind.dialect.name == "sqlite"
    foreign_keys_enabled = (
        bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar()) if is_sqlite else None
    )
    if is_sqlite:
        _set_sqlite_foreign_keys(bind, False)
    try:
        if is_sqlite:
            with op.batch_alter_table("rotation_cycle", recreate="always") as batch_op:
                batch_op.drop_constraint(OLD_CONSTRAINT, type_="unique")
        else:
            op.drop_constraint(OLD_CONSTRAINT, "rotation_cycle", type_="unique")

        if bind.dialect.name == "mysql":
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
        else:
            op.create_index(
                INDEX,
                "rotation_cycle",
                COLUMNS,
                unique=True,
                sqlite_where=sa.text(PREDICATE),
                postgresql_where=sa.text(PREDICATE),
            )
    finally:
        if is_sqlite:
            _set_sqlite_foreign_keys(bind, bool(foreign_keys_enabled))
