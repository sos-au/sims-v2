"""Sevadar operational placement + attendance centre + seva scope triggers.

Revision ID: 0092_sevadar_operational_placement
Revises: 0091_id_card_placeholder_photos
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision = "0092_sevadar_operational_placement"
down_revision = "0091_id_card_placeholder_photos"
branch_labels = None
depends_on = None

_TRIGGERS = (
    "trg_seva_scope_insert",
    "trg_seva_scope_update",
    "trg_event_seva_scope_update",
    "trg_sangat_seva_scope_update",
    "trg_sevadar_seva_scope_update",
    "trg_seva_area_seva_scope_update",
)

_PLACEMENT_ACTIVE = (
    "EXISTS ("
    "SELECT 1 FROM sevadar_operational_placement AS p "
    "WHERE p.sevadar_id = {sevadar_ref} "
    "AND p.centre_id = {centre_ref} "
    "AND p.status = 'ACTIVE' "
    "AND (p.valid_to IS NULL OR p.valid_to > {now_expr})"
    ")"
)


def _drop_triggers(bind) -> None:
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for name in _TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _sqlite_centre_ok(sevadar_id_expr: str, event_centre_expr: str, sangat_centre_expr: str) -> str:
    placement = _PLACEMENT_ACTIVE.format(
        sevadar_ref=sevadar_id_expr,
        centre_ref=event_centre_expr,
        now_expr="datetime('now')",
    )
    return f"({event_centre_expr} = {sangat_centre_expr} OR {placement})"


def _mysql_centre_ok(sevadar_id_expr: str, event_centre_expr: str, sangat_centre_expr: str) -> str:
    placement = _PLACEMENT_ACTIVE.format(
        sevadar_ref=sevadar_id_expr,
        centre_ref=event_centre_expr,
        now_expr="UTC_TIMESTAMP(6)",
    )
    return f"({event_centre_expr} = {sangat_centre_expr} OR {placement})"


def _create_sqlite_triggers() -> None:
    centre_ok = _sqlite_centre_ok('NEW."sevadar_id"', 'event."centre_id"', 'sangat."centre_id"')
    op.execute(
        f"""CREATE TRIGGER "trg_seva_scope_insert"
        BEFORE INSERT ON "seva" FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event" AS event
            JOIN "seva_area" AS area ON area."id" = NEW."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = NEW."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE event."id" = NEW."event_id"
            AND {centre_ok}
            AND event."event_type_id" = area."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'seva centre and event type must match');
        END"""
    )
    op.execute(
        f"""CREATE TRIGGER "trg_seva_scope_update"
        BEFORE UPDATE OF "sevadar_id", "event_id", "seva_area_id" ON "seva"
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event" AS event
            JOIN "seva_area" AS area ON area."id" = NEW."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = NEW."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE event."id" = NEW."event_id"
            AND {centre_ok}
            AND event."event_type_id" = area."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'seva centre and event type must match');
        END"""
    )
    event_centre_ok = _sqlite_centre_ok(
        'seva."sevadar_id"', 'NEW."centre_id"', 'sangat."centre_id"'
    )
    op.execute(
        f"""CREATE TRIGGER "trg_event_seva_scope_update"
        BEFORE UPDATE OF "centre_id", "event_type_id" ON "event"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "seva_area" AS area ON area."id" = seva."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = seva."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE seva."event_id" = OLD."id"
            AND (NOT {event_centre_ok}
                OR NEW."event_type_id" <> area."event_type_id")
        ) BEGIN
            SELECT RAISE(ABORT, 'event change would invalidate seva assignment');
        END"""
    )
    sangat_ok = _sqlite_centre_ok(
        'seva."sevadar_id"', 'event."centre_id"', 'NEW."centre_id"'
    )
    op.execute(
        f"""CREATE TRIGGER "trg_sangat_seva_scope_update"
        BEFORE UPDATE OF "centre_id" ON "sangat"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = seva."sevadar_id"
            WHERE sevadar."sangat_id" = OLD."id"
            AND NOT {sangat_ok}
        ) BEGIN
            SELECT RAISE(ABORT, 'centre change would invalidate seva assignment');
        END"""
    )
    sevadar_ok = _sqlite_centre_ok(
        'OLD."id"', 'event."centre_id"', 'sangat."centre_id"'
    )
    op.execute(
        f"""CREATE TRIGGER "trg_sevadar_seva_scope_update"
        BEFORE UPDATE OF "sangat_id" ON "sevadar"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sangat" AS sangat ON sangat."id" = NEW."sangat_id"
            WHERE seva."sevadar_id" = OLD."id"
            AND NOT {sevadar_ok}
        ) BEGIN
            SELECT RAISE(ABORT, 'sevadar move would invalidate seva assignment');
        END"""
    )
    op.execute(
        """CREATE TRIGGER "trg_seva_area_seva_scope_update"
        BEFORE UPDATE OF "event_type_id" ON "seva_area"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            WHERE seva."seva_area_id" = OLD."id"
            AND event."event_type_id" <> NEW."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'event type change would invalidate seva assignment');
        END"""
    )


def _create_mysql_triggers() -> None:
    centre_ok = _mysql_centre_ok("NEW.`sevadar_id`", "event.`centre_id`", "sangat.`centre_id`")
    op.execute(
        f"""CREATE TRIGGER `trg_seva_scope_insert`
        BEFORE INSERT ON `seva` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event` AS event
                JOIN `seva_area` AS area ON area.`id` = NEW.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = NEW.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE event.`id` = NEW.`event_id`
                AND {centre_ok}
                AND event.`event_type_id` = area.`event_type_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'seva centre and event type must match';
            END IF;
        END"""
    )
    op.execute(
        f"""CREATE TRIGGER `trg_seva_scope_update`
        BEFORE UPDATE ON `seva` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event` AS event
                JOIN `seva_area` AS area ON area.`id` = NEW.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = NEW.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE event.`id` = NEW.`event_id`
                AND {centre_ok}
                AND event.`event_type_id` = area.`event_type_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'seva centre and event type must match';
            END IF;
        END"""
    )
    event_centre_ok = _mysql_centre_ok(
        "seva.`sevadar_id`", "NEW.`centre_id`", "sangat.`centre_id`"
    )
    op.execute(
        f"""CREATE TRIGGER `trg_event_seva_scope_update`
        BEFORE UPDATE ON `event`
        FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `seva_area` AS area ON area.`id` = seva.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = seva.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE seva.`event_id` = OLD.`id`
                AND (NOT {event_centre_ok}
                    OR NEW.`event_type_id` <> area.`event_type_id`)
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'event change would invalidate seva assignment';
            END IF;
        END"""
    )
    sangat_ok = _mysql_centre_ok(
        "seva.`sevadar_id`", "event.`centre_id`", "NEW.`centre_id`"
    )
    op.execute(
        f"""CREATE TRIGGER `trg_sangat_seva_scope_update`
        BEFORE UPDATE ON `sangat` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = seva.`sevadar_id`
                WHERE sevadar.`sangat_id` = OLD.`id`
                AND NOT {sangat_ok}
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'centre change would invalidate seva assignment';
            END IF;
        END"""
    )
    sevadar_ok = _mysql_centre_ok("OLD.`id`", "event.`centre_id`", "sangat.`centre_id`")
    op.execute(
        f"""CREATE TRIGGER `trg_sevadar_seva_scope_update`
        BEFORE UPDATE ON `sevadar` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sangat` AS sangat ON sangat.`id` = NEW.`sangat_id`
                WHERE seva.`sevadar_id` = OLD.`id`
                AND NOT {sevadar_ok}
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'sevadar move would invalidate seva assignment';
            END IF;
        END"""
    )
    op.execute(
        """CREATE TRIGGER `trg_seva_area_seva_scope_update`
        BEFORE UPDATE ON `seva_area` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                WHERE seva.`seva_area_id` = OLD.`id`
                AND event.`event_type_id` <> NEW.`event_type_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'event type change would invalidate seva assignment';
            END IF;
        END"""
    )


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(f"Operational placement is not implemented for {bind.dialect.name}")

    op.create_table(
        "sevadar_operational_placement",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sevadar_id", sa.String(length=36), sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("centre_id", sa.String(length=36), sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ACTIVE"),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_sevadar_operational_placement_sevadar_id",
        "sevadar_operational_placement",
        ["sevadar_id"],
    )
    op.create_index(
        "ix_sevadar_placement_centre",
        "sevadar_operational_placement",
        ["centre_id"],
    )
    # Unique among ACTIVE rows. SQLite supports partial indexes; MySQL relies on
    # service-layer checks (same pattern as 0046_seva_demand).
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE UNIQUE INDEX uq_sevadar_placement_active "
            "ON sevadar_operational_placement (sevadar_id, centre_id) "
            "WHERE status = 'ACTIVE'"
        )

    with op.batch_alter_table("sevadar_attendance") as batch_op:
        batch_op.add_column(sa.Column("centre_id", sa.String(length=36), nullable=True))
    bind.execute(
        text(
            "UPDATE sevadar_attendance SET centre_id = ("
            "SELECT m.centre_id FROM sevadar s "
            "JOIN sangat m ON m.id = s.sangat_id "
            "WHERE s.id = sevadar_attendance.sevadar_id"
            ") WHERE centre_id IS NULL"
        )
    )
    orphan = int(
        bind.execute(
            text("SELECT COUNT(*) FROM sevadar_attendance WHERE centre_id IS NULL")
        ).scalar_one()
    )
    if orphan:
        raise RuntimeError(
            f"Cannot backfill sevadar_attendance.centre_id: {orphan} orphan row(s)"
        )
    with op.batch_alter_table("sevadar_attendance") as batch_op:
        batch_op.alter_column("centre_id", existing_type=sa.String(length=36), nullable=False)
        batch_op.create_foreign_key(
            "fk_sevadar_attendance_centre",
            "centre",
            ["centre_id"],
            ["id"],
        )
        batch_op.create_index("ix_sevadar_attendance_centre_id", ["centre_id"])

    _drop_triggers(bind)
    if bind.dialect.name == "sqlite":
        _create_sqlite_triggers()
    else:
        _create_mysql_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(f"Operational placement is not implemented for {bind.dialect.name}")
    _drop_triggers(bind)
    # Numeric revision modules cannot be imported via dotted path (0052_...).
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent / "0052_seva_assignment_integrity.py"
    spec = importlib.util.spec_from_file_location("seva_assignment_integrity_0052", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load 0052_seva_assignment_integrity for downgrade")
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    if bind.dialect.name == "sqlite":
        base._create_sqlite_triggers()
    else:
        base._create_mysql_triggers()

    with op.batch_alter_table("sevadar_attendance") as batch_op:
        batch_op.drop_constraint("fk_sevadar_attendance_centre", type_="foreignkey")
        batch_op.drop_index("ix_sevadar_attendance_centre_id")
        batch_op.drop_column("centre_id")
    if bind.dialect.name == "sqlite":
        op.execute("DROP INDEX IF EXISTS uq_sevadar_placement_active")
    op.drop_index("ix_sevadar_placement_centre", table_name="sevadar_operational_placement")
    op.drop_index(
        "ix_sevadar_operational_placement_sevadar_id",
        table_name="sevadar_operational_placement",
    )
    op.drop_table("sevadar_operational_placement")
