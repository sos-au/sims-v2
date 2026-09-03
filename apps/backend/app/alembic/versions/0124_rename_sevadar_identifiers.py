"""Rename imported SIMS v1 identifiers and persist the historical card ID."""

from __future__ import annotations

from contextlib import contextmanager
from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0124_rename_sevadar_identifiers"
down_revision = "0123_restore_rotation_cycle_uniqueness"
branch_labels = None
depends_on = None

OLD_INDEX = "ix_sevadar_legacy_id"
SIMSV1_ID_INDEX = "ix_sevadar_simsv1_sevadar_id"
SIMSV1_CARD_INDEX = "ix_sevadar_simsv1_card_id"
STATE_PREFIXES = {
    "NSW": "2",
    "VIC": "3",
    "QLD": "4",
    "SA": "5",
    "WA": "6",
    "TAS": "7",
    "ACT": "25",
    "NT": "0",
}


@contextmanager
def _sqlite_foreign_keys_disabled(bind):
    if bind.dialect.name != "sqlite":
        yield
        return
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    with trigger_module._sqlite_foreign_keys_disabled(bind):
        yield


def _drop_rebuild_triggers(bind) -> None:
    if bind.dialect.name in {"sqlite", "mysql"}:
        import_module("app.alembic.versions.0101_sevadar_photo_pointer")._drop_rebuild_triggers(
            bind
        )


def _restore_rebuild_triggers(bind) -> None:
    module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    if bind.dialect.name == "sqlite":
        module._restore_sqlite_triggers(bind)
    elif bind.dialect.name == "mysql":
        module._restore_mysql_triggers(bind)


def _rename_and_add_columns(bind) -> None:
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite:
        with op.batch_alter_table("sevadar", recreate="always") as batch_op:
            batch_op.alter_column(
                "legacy_sevadar_id",
                new_column_name="simsv1_sevadar_id",
                existing_type=sa.Integer(),
                existing_nullable=True,
            )
            batch_op.add_column(sa.Column("simsv1_card_id", sa.String(length=32), nullable=True))
        return

    op.alter_column(
        "sevadar",
        "legacy_sevadar_id",
        new_column_name="simsv1_sevadar_id",
        existing_type=sa.Integer(),
        existing_nullable=True,
    )
    op.add_column("sevadar", sa.Column("simsv1_card_id", sa.String(length=32), nullable=True))


def _backfill_card_ids(bind) -> None:
    rows = bind.execute(
        sa.text(
            "SELECT sd.id, sd.simsv1_sevadar_id, c.state "
            "FROM sevadar sd "
            "JOIN sangat m ON m.id = sd.sangat_id "
            "JOIN centre c ON c.id = m.centre_id "
            "WHERE sd.simsv1_sevadar_id IS NOT NULL"
        )
    ).mappings()
    update = sa.text(
        "UPDATE sevadar SET simsv1_card_id = :card_id "
        "WHERE id = :sevadar_id AND simsv1_card_id IS NULL"
    )
    for row in rows:
        state = str(row["state"]).strip().upper() if row["state"] is not None else None
        prefix = STATE_PREFIXES.get(state, "99")
        bind.execute(
            update,
            {
                "card_id": f"{prefix}{row['simsv1_sevadar_id']}",
                "sevadar_id": row["id"],
            },
        )


def upgrade() -> None:
    bind = op.get_bind()
    _drop_rebuild_triggers(bind)
    try:
        with _sqlite_foreign_keys_disabled(bind):
            op.drop_index(OLD_INDEX, table_name="sevadar")
            _rename_and_add_columns(bind)
            op.create_index(SIMSV1_ID_INDEX, "sevadar", ["simsv1_sevadar_id"])
            op.create_index(SIMSV1_CARD_INDEX, "sevadar", ["simsv1_card_id"])
            _backfill_card_ids(bind)
    finally:
        _restore_rebuild_triggers(bind)


def downgrade() -> None:
    bind = op.get_bind()
    _drop_rebuild_triggers(bind)
    try:
        with _sqlite_foreign_keys_disabled(bind):
            op.drop_index(SIMSV1_CARD_INDEX, table_name="sevadar")
            op.drop_index(SIMSV1_ID_INDEX, table_name="sevadar")
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("sevadar", recreate="always") as batch_op:
                    batch_op.drop_column("simsv1_card_id")
                    batch_op.alter_column(
                        "simsv1_sevadar_id",
                        new_column_name="legacy_sevadar_id",
                        existing_type=sa.Integer(),
                        existing_nullable=True,
                    )
            else:
                op.drop_column("sevadar", "simsv1_card_id")
                op.alter_column(
                    "sevadar",
                    "simsv1_sevadar_id",
                    new_column_name="legacy_sevadar_id",
                    existing_type=sa.Integer(),
                    existing_nullable=True,
                )
            op.create_index(OLD_INDEX, "sevadar", ["legacy_sevadar_id"])
    finally:
        _restore_rebuild_triggers(bind)
