"""Restrict the seva scope centre-move guards to live seva assignments.

The four centre-move guards introduced in 0092 matched every seva row that had
ever existed, so a CLOSED or soft-deleted assignment blocked a sangat person,
sevadar, event or seva area from ever moving centre again. Ending the seva did
not release them, and no operational placement could be issued at their own
home centre to satisfy the guard instead.

Every other reader of seva treats ``status = 'ACTIVE' AND deleted_at IS NULL``
as the live set. These guards now agree with it. The two seva write guards
(``trg_seva_scope_insert`` and ``trg_seva_scope_update``) keep validating every
row they touch regardless of status, so an invalid assignment still cannot be
written.

Revision ID: 0136_live_seva_centre_move_guards
Revises: 0135_widen_audit_value_columns
"""

from __future__ import annotations

from importlib import import_module

from alembic import op

revision = "0136_live_seva_centre_move_guards"
down_revision = "0135_widen_audit_value_columns"
branch_labels = None
depends_on = None

# Only the centre-move guards change. The seva write guards are left in place.
_MOVE_GUARDS = (
    "trg_event_seva_scope_update",
    "trg_sangat_seva_scope_update",
    "trg_sevadar_seva_scope_update",
    "trg_seva_area_seva_scope_update",
)

_ALL_GUARDS = (
    "trg_seva_scope_insert",
    "trg_seva_scope_update",
    *_MOVE_GUARDS,
)

_SQLITE_LIVE_SEVA = 'seva."status" = \'ACTIVE\' AND seva."deleted_at" IS NULL'
_MYSQL_LIVE_SEVA = "seva.`status` = 'ACTIVE' AND seva.`deleted_at` IS NULL"


def _origin():
    """0092 owns the centre/placement predicate; reuse it rather than copy it."""
    return import_module("app.alembic.versions.0092_sevadar_operational_placement")


def _drop(bind, names) -> None:
    quote = "`" if bind.dialect.name == "mysql" else '"'
    for name in names:
        op.execute(f"DROP TRIGGER IF EXISTS {quote}{name}{quote}")


def _create_sqlite_move_guards() -> None:
    centre_ok = _origin()._sqlite_centre_ok

    event_centre_ok = centre_ok('seva."sevadar_id"', 'NEW."centre_id"', 'sangat."centre_id"')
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
            AND {_SQLITE_LIVE_SEVA}
            AND (NOT {event_centre_ok}
                OR NEW."event_type_id" <> area."event_type_id")
        ) BEGIN
            SELECT RAISE(ABORT, 'event change would invalidate seva assignment');
        END"""
    )

    sangat_ok = centre_ok('seva."sevadar_id"', 'event."centre_id"', 'NEW."centre_id"')
    op.execute(
        f"""CREATE TRIGGER "trg_sangat_seva_scope_update"
        BEFORE UPDATE OF "centre_id" ON "sangat"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sevadar" AS sevadar ON sevadar."id" = seva."sevadar_id"
            WHERE sevadar."sangat_id" = OLD."id"
            AND {_SQLITE_LIVE_SEVA}
            AND NOT {sangat_ok}
        ) BEGIN
            SELECT RAISE(ABORT, 'centre change would invalidate seva assignment');
        END"""
    )

    sevadar_ok = centre_ok('OLD."id"', 'event."centre_id"', 'sangat."centre_id"')
    op.execute(
        f"""CREATE TRIGGER "trg_sevadar_seva_scope_update"
        BEFORE UPDATE OF "sangat_id" ON "sevadar"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            JOIN "sangat" AS sangat ON sangat."id" = NEW."sangat_id"
            WHERE seva."sevadar_id" = OLD."id"
            AND {_SQLITE_LIVE_SEVA}
            AND NOT {sevadar_ok}
        ) BEGIN
            SELECT RAISE(ABORT, 'sevadar move would invalidate seva assignment');
        END"""
    )

    op.execute(
        f"""CREATE TRIGGER "trg_seva_area_seva_scope_update"
        BEFORE UPDATE OF "event_type_id" ON "seva_area"
        FOR EACH ROW
        WHEN EXISTS (
            SELECT 1 FROM "seva" AS seva
            JOIN "event" AS event ON event."id" = seva."event_id"
            WHERE seva."seva_area_id" = OLD."id"
            AND {_SQLITE_LIVE_SEVA}
            AND event."event_type_id" <> NEW."event_type_id"
        ) BEGIN
            SELECT RAISE(ABORT, 'event type change would invalidate seva assignment');
        END"""
    )


def _create_mysql_move_guards() -> None:
    centre_ok = _origin()._mysql_centre_ok

    event_centre_ok = centre_ok("seva.`sevadar_id`", "NEW.`centre_id`", "sangat.`centre_id`")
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
                AND {_MYSQL_LIVE_SEVA}
                AND (NOT {event_centre_ok}
                    OR NEW.`event_type_id` <> area.`event_type_id`)
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'event change would invalidate seva assignment';
            END IF;
        END"""
    )

    sangat_ok = centre_ok("seva.`sevadar_id`", "event.`centre_id`", "NEW.`centre_id`")
    op.execute(
        f"""CREATE TRIGGER `trg_sangat_seva_scope_update`
        BEFORE UPDATE ON `sangat` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sevadar` AS sevadar ON sevadar.`id` = seva.`sevadar_id`
                WHERE sevadar.`sangat_id` = OLD.`id`
                AND {_MYSQL_LIVE_SEVA}
                AND NOT {sangat_ok}
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'centre change would invalidate seva assignment';
            END IF;
        END"""
    )

    sevadar_ok = centre_ok("OLD.`id`", "event.`centre_id`", "sangat.`centre_id`")
    op.execute(
        f"""CREATE TRIGGER `trg_sevadar_seva_scope_update`
        BEFORE UPDATE ON `sevadar` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                JOIN `sangat` AS sangat ON sangat.`id` = NEW.`sangat_id`
                WHERE seva.`sevadar_id` = OLD.`id`
                AND {_MYSQL_LIVE_SEVA}
                AND NOT {sevadar_ok}
            ) THEN
                SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'sevadar move would invalidate seva assignment';
            END IF;
        END"""
    )

    op.execute(
        f"""CREATE TRIGGER `trg_seva_area_seva_scope_update`
        BEFORE UPDATE ON `seva_area` FOR EACH ROW BEGIN
            IF EXISTS (
                SELECT 1 FROM `seva` AS seva
                JOIN `event` AS event ON event.`id` = seva.`event_id`
                WHERE seva.`seva_area_id` = OLD.`id`
                AND {_MYSQL_LIVE_SEVA}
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
        raise RuntimeError(f"Seva scope guards are not implemented for {bind.dialect.name}")
    _drop(bind, _MOVE_GUARDS)
    if bind.dialect.name == "sqlite":
        _create_sqlite_move_guards()
    else:
        _create_mysql_move_guards()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "mysql"}:
        raise RuntimeError(f"Seva scope guards are not implemented for {bind.dialect.name}")
    # 0092 builds all six guards in one call, so all six are dropped first. The
    # two write guards are rebuilt identically.
    _drop(bind, _ALL_GUARDS)
    origin = _origin()
    if bind.dialect.name == "sqlite":
        origin._create_sqlite_triggers()
    else:
        origin._create_mysql_triggers()
