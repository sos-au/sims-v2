"""Enforce valid Sangat attendance headcounts.

Revision ID: 0044_sangat_attendance_integrity
Revises: 0043_tour_eoi_source_capture
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import inspect, text

revision = "0044_sangat_attendance_integrity"
down_revision = "0043_tour_eoi_source_capture"
branch_labels = None
depends_on = None

CHECK_NAME = "ck_sangat_attendance_counts_non_negative"
CHECK_SQL = (
    "cars >= 0 AND adults_main_hall >= 0 AND adults_family_area >= 0 "
    "AND children_family_area >= 0 AND children_story_time >= 0 "
    "AND children_life_talk >= 0 AND sangat_in_buses >= 0"
)
INVALID_ROWS_SQL = f"SELECT COUNT(*) FROM sangat_attendance WHERE NOT ({CHECK_SQL})"


def _restore_updated_at_trigger() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(
            'CREATE TRIGGER IF NOT EXISTS "trg_sangat_attendance_updated_at" '
            'AFTER UPDATE ON "sangat_attendance" '
            'FOR EACH ROW WHEN NEW."updated_at" = OLD."updated_at" BEGIN '
            'UPDATE "sangat_attendance" SET "updated_at" = '
            "STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
            'WHERE "id" = NEW."id"; END'
        )
        return
    if bind.dialect.name == "mysql":
        op.execute("DROP TRIGGER IF EXISTS `trg_sangat_attendance_updated_at`")
        op.execute(
            "CREATE TRIGGER `trg_sangat_attendance_updated_at` "
            "BEFORE UPDATE ON `sangat_attendance` FOR EACH ROW BEGIN "
            "IF NEW.`updated_at` = OLD.`updated_at` THEN "
            "SET NEW.`updated_at` = UTC_TIMESTAMP(6); END IF; END"
        )
        return
    raise RuntimeError(f"Sangat attendance integrity is not implemented for {bind.dialect.name}")


def _has_check_constraint(bind) -> bool:
    return any(
        item.get("name") == CHECK_NAME
        for item in inspect(bind).get_check_constraints("sangat_attendance")
    )


def upgrade() -> None:
    bind = op.get_bind()
    invalid_rows = int(bind.execute(text(INVALID_ROWS_SQL)).scalar_one())
    if invalid_rows:
        raise RuntimeError(
            "Cannot add Sangat attendance count checks: "
            f"{invalid_rows} invalid row(s) require reconciliation"
        )
    if _has_check_constraint(bind):
        _restore_updated_at_trigger()
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sangat_attendance", recreate="always") as batch_op:
            batch_op.create_check_constraint(CHECK_NAME, CHECK_SQL)
    elif bind.dialect.name == "mysql":
        op.create_check_constraint(CHECK_NAME, "sangat_attendance", CHECK_SQL)
    else:
        raise RuntimeError(
            f"Sangat attendance integrity is not implemented for {bind.dialect.name}"
        )
    _restore_updated_at_trigger()


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_check_constraint(bind):
        _restore_updated_at_trigger()
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("sangat_attendance", recreate="always") as batch_op:
            batch_op.drop_constraint(CHECK_NAME, type_="check")
    elif bind.dialect.name == "mysql":
        op.drop_constraint(CHECK_NAME, "sangat_attendance", type_="check")
    else:
        raise RuntimeError(
            f"Sangat attendance integrity is not implemented for {bind.dialect.name}"
        )
    _restore_updated_at_trigger()
