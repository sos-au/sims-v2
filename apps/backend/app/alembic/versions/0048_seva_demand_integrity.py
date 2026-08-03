"""Enforce safe active demand rows across supported databases.

Revision ID: 0048_seva_demand_integrity
Revises: 0047_default_seva_area_leaves
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import inspect, text

revision = "0048_seva_demand_integrity"
down_revision = "0047_default_seva_area_leaves"
branch_labels = None
depends_on = None

CHECK_NAME = "ck_seva_demand_required_count"
CHECK_SQL = "required_count >= 0"
MYSQL_INDEX = "uq_seva_demand_event_area_active"


def _has_check(bind) -> bool:
    return any(
        item.get("name") == CHECK_NAME
        for item in inspect(bind).get_check_constraints("seva_demand")
    )


def _has_column(bind, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(bind).get_columns("seva_demand"))


def _has_index(bind, name: str) -> bool:
    return any(item.get("name") == name for item in inspect(bind).get_indexes("seva_demand"))


def _duplicate_active_count(bind) -> int:
    return int(
        bind.execute(
            text(
                "SELECT COUNT(*) FROM ("
                "SELECT event_id, seva_area_id FROM seva_demand "
                "WHERE deleted_at IS NULL "
                "GROUP BY event_id, seva_area_id HAVING COUNT(*) > 1"
                ") AS duplicate_rows"
            )
        ).scalar_one()
    )


def upgrade() -> None:
    bind = op.get_bind()
    invalid = int(
        bind.execute(
            text("SELECT COUNT(*) FROM seva_demand WHERE required_count < 0")
        ).scalar_one()
    )
    if invalid:
        raise RuntimeError(f"Cannot add demand count check: {invalid} invalid row(s)")

    if bind.dialect.name == "sqlite":
        if not _has_check(bind):
            with op.batch_alter_table("seva_demand", recreate="always") as batch_op:
                batch_op.create_check_constraint(CHECK_NAME, CHECK_SQL)
        return
    if bind.dialect.name == "mysql":
        duplicates = _duplicate_active_count(bind)
        if duplicates:
            raise RuntimeError(
                "Cannot add active demand uniqueness: "
                f"{duplicates} duplicate key group(s)"
            )
        if not _has_check(bind):
            op.create_check_constraint(CHECK_NAME, "seva_demand", CHECK_SQL)
        if not _has_column(bind, "active_key"):
            op.execute(
                "ALTER TABLE `seva_demand` ADD COLUMN `active_key` VARCHAR(80) "
                "GENERATED ALWAYS AS "
                "(CASE WHEN `deleted_at` IS NULL "
                "THEN CONCAT(`event_id`, ':', `seva_area_id`) ELSE NULL END) STORED"
            )
        if not _has_index(bind, MYSQL_INDEX):
            op.create_index(MYSQL_INDEX, "seva_demand", ["active_key"], unique=True)
        return
    raise RuntimeError(f"Seva demand integrity is not implemented for {bind.dialect.name}")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        if _has_check(bind):
            with op.batch_alter_table("seva_demand", recreate="always") as batch_op:
                batch_op.drop_constraint(CHECK_NAME, type_="check")
        return
    if bind.dialect.name == "mysql":
        if _has_index(bind, MYSQL_INDEX):
            op.drop_index(MYSQL_INDEX, table_name="seva_demand")
        if _has_column(bind, "active_key"):
            op.drop_column("seva_demand", "active_key")
        if _has_check(bind):
            op.drop_constraint(CHECK_NAME, "seva_demand", type_="check")
        return
    raise RuntimeError(f"Seva demand integrity is not implemented for {bind.dialect.name}")
