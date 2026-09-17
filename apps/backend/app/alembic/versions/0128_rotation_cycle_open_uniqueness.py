"""Allow a further rotation cycle after the previous cycle is finished."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import sqlalchemy as sa
from alembic import op

revision = "0128_rotation_cycle_open_uniqueness"
down_revision = "0127_restricted_auth_sessions"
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


@contextmanager
def _sqlite_foreign_keys_disabled(bind) -> Iterator[None]:
    """Temporarily disable SQLite FKs for Alembic's table recreation."""
    if bind.dialect.name != "sqlite":
        yield
        return

    previously_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
    if previously_enabled:
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        yield
    finally:
        if previously_enabled:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")


def upgrade() -> None:
    bind = op.get_bind()
    duplicate = _find_duplicate(bind, PREDICATE)
    if duplicate is not None:
        _raise_duplicate(
            "Cannot enforce one open rotation cycle per centre/category/year", duplicate
        )

    is_sqlite = bind.dialect.name == "sqlite"
    with _sqlite_foreign_keys_disabled(bind):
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
        else:
            op.create_index(
                INDEX,
                "rotation_cycle",
                COLUMNS,
                unique=True,
                sqlite_where=sa.text(PREDICATE),
                postgresql_where=sa.text(PREDICATE),
            )


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = _find_duplicate(bind)
    if duplicate is not None:
        _raise_duplicate("Cannot restore one rotation cycle per centre/category/year", duplicate)

    is_sqlite = bind.dialect.name == "sqlite"
    with _sqlite_foreign_keys_disabled(bind):
        op.drop_index(INDEX, table_name="rotation_cycle")
        if bind.dialect.name == "mysql":
            op.drop_column("rotation_cycle", "open_cycle_key")

        if is_sqlite:
            with op.batch_alter_table("rotation_cycle", recreate="always") as batch_op:
                batch_op.create_unique_constraint(OLD_CONSTRAINT, COLUMNS)
        else:
            op.create_unique_constraint(OLD_CONSTRAINT, "rotation_cycle", COLUMNS)
