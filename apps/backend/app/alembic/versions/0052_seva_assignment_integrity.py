"""Enforce centre and event-type agreement for seva assignments.

Revision ID: 0052_seva_assignment_integrity
Revises: 0051_sangat_attendance_centre
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0052_seva_assignment_integrity"
down_revision = "0051_sangat_attendance_centre"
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


def _invalid_rows(bind) -> int:
    return int(
        bind.execute(
            text(
                "SELECT COUNT(*) FROM seva "
                "JOIN event ON event.id = seva.event_id "
                "JOIN seva_area ON seva_area.id = seva.seva_area_id "
                "JOIN sevadar ON sevadar.id = seva.sevadar_id "
                "JOIN sangat ON sangat.id = sevadar.sangat_id "
                "WHERE event.centre_id <> sangat.centre_id "
                "OR event.event_type_id <> seva_area.event_type_id"
            )
        ).scalar_one()
    )


def _drop_triggers(bind) -> None:
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for name in _TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _create_sqlite_triggers() -> None:
    op.execute(
        """CREATE TRIGGER "trg_seva_scope_insert"
        BEFORE INSERT ON "seva" FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event" AS event
            JOIN "seva_area" AS area ON area."id" = NEW."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = NEW."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE event."id" = NEW."event_id"
            AND event."centre_id" = sangat."centre_id"
            AND event."event_type_id" = area."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'seva centre and event type must match');
        END"""
    )
    op.execute(
        """CREATE TRIGGER "trg_seva_scope_update"
        BEFORE UPDATE OF "sevadar_id", "event_id", "seva_area_id" ON "seva"
        FOR EACH ROW
        WHEN NOT EXISTS (
            SELECT 1 FROM "event" AS event
            JOIN "seva_area" AS area ON area."id" = NEW."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = NEW."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE event."id" = NEW."event_id"
            AND event."centre_id" = sangat."centre_id"
            AND event."event_type_id" = area."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'seva centre and event type must match');
        END"""
    )
    op.execute(
        """CREATE TRIGGER "trg_event_seva_scope_update"
        BEFORE UPDATE OF "centre_id", "event_type_id" ON "event"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "seva_area" AS area ON area."id" = seva."seva_area_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = seva."sevadar_id"
            JOIN "sangat" AS sangat ON sangat."id" = sevadar."sangat_id"
            WHERE seva."event_id" = OLD."id"
            AND (NEW."centre_id" <> sangat."centre_id"
                OR NEW."event_type_id" <> area."event_type_id")
        ) BEGIN
            SELECT RAISE(ABORT, 'event change would invalidate seva assignment');
        END"""
    )
    op.execute(
        """CREATE TRIGGER "trg_sangat_seva_scope_update"
        BEFORE UPDATE OF "centre_id" ON "sangat"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = seva."sevadar_id"
            WHERE sevadar."sangat_id" = OLD."id"
            AND event."centre_id" <> NEW."centre_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'centre change would invalidate seva assignment');
        END"""
    )
    op.execute(
        """CREATE TRIGGER "trg_sevadar_seva_scope_update"
        BEFORE UPDATE OF "sangat_id" ON "sevadar"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sangat" AS sangat ON sangat."id" = NEW."sangat_id"
            WHERE seva."sevadar_id" = OLD."id"
            AND event."centre_id" <> sangat."centre_id"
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
    op.execute(
        """CREATE TRIGGER `trg_seva_scope_insert`
        BEFORE INSERT ON `seva` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event` AS event
                JOIN `seva_area` AS area ON area.`id` = NEW.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = NEW.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE event.`id` = NEW.`event_id`
                AND event.`centre_id` = sangat.`centre_id`
                AND event.`event_type_id` = area.`event_type_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'seva centre and event type must match';
            END IF;
        END"""
    )
    op.execute(
        """CREATE TRIGGER `trg_seva_scope_update`
        BEFORE UPDATE ON `seva` FOR EACH ROW BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM `event` AS event
                JOIN `seva_area` AS area ON area.`id` = NEW.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = NEW.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE event.`id` = NEW.`event_id`
                AND event.`centre_id` = sangat.`centre_id`
                AND event.`event_type_id` = area.`event_type_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'seva centre and event type must match';
            END IF;
        END"""
    )
    op.execute(
        """CREATE TRIGGER `trg_event_seva_scope_update`
        BEFORE UPDATE ON `event`
        FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `seva_area` AS area ON area.`id` = seva.`seva_area_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = seva.`sevadar_id`
                JOIN `sangat` AS sangat ON sangat.`id` = sevadar.`sangat_id`
                WHERE seva.`event_id` = OLD.`id`
                AND (NEW.`centre_id` <> sangat.`centre_id`
                    OR NEW.`event_type_id` <> area.`event_type_id`)
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'event change would invalidate seva assignment';
            END IF;
        END"""
    )
    op.execute(
        """CREATE TRIGGER `trg_sangat_seva_scope_update`
        BEFORE UPDATE ON `sangat` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = seva.`sevadar_id`
                WHERE sevadar.`sangat_id` = OLD.`id`
                AND event.`centre_id` <> NEW.`centre_id`
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'centre change would invalidate seva assignment';
            END IF;
        END"""
    )
    op.execute(
        """CREATE TRIGGER `trg_sevadar_seva_scope_update`
        BEFORE UPDATE ON `sevadar` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sangat` AS sangat ON sangat.`id` = NEW.`sangat_id`
                WHERE seva.`sevadar_id` = OLD.`id`
                AND event.`centre_id` <> sangat.`centre_id`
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
        raise RuntimeError(f"Seva assignment integrity is not implemented for {bind.dialect.name}")
    invalid = _invalid_rows(bind)
    if invalid:
        raise RuntimeError(
            f"Cannot enforce seva assignment scope: {invalid} invalid row(s) require reconciliation"
        )
    _drop_triggers(bind)
    if bind.dialect.name == "sqlite":
        _create_sqlite_triggers()
    else:
        _create_mysql_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(f"Seva assignment integrity is not implemented for {bind.dialect.name}")
    _drop_triggers(bind)
