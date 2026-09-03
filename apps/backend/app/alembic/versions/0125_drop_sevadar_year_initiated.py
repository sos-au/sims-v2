"""Remove the obsolete Sevadar year-initiated field."""

from __future__ import annotations

from contextlib import contextmanager
from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0125_drop_sevadar_year_initiated"
down_revision = "0124_rename_sevadar_identifiers"
branch_labels = None
depends_on = None


def _drop_rebuild_triggers(bind) -> None:
    if bind.dialect.name in {"sqlite", "mysql"}:
        import_module("app.alembic.versions.0101_sevadar_photo_pointer")._drop_rebuild_triggers(
            bind
        )


@contextmanager
def _sqlite_foreign_keys_disabled(bind):
    if bind.dialect.name != "sqlite":
        yield
        return
    trigger_module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    with trigger_module._sqlite_foreign_keys_disabled(bind):
        yield


def _restore_rebuild_triggers(bind) -> None:
    module = import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    if bind.dialect.name == "sqlite":
        module._restore_sqlite_triggers(bind)
    elif bind.dialect.name == "mysql":
        module._restore_mysql_triggers(bind)


def upgrade() -> None:
    bind = op.get_bind()
    _drop_rebuild_triggers(bind)
    try:
        with _sqlite_foreign_keys_disabled(bind):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("sevadar", recreate="always") as batch_op:
                    batch_op.drop_column("year_initiated")
            else:
                op.drop_column("sevadar", "year_initiated")
    finally:
        _restore_rebuild_triggers(bind)


def downgrade() -> None:
    bind = op.get_bind()
    column = sa.Column("year_initiated", sa.SmallInteger(), nullable=True)
    _drop_rebuild_triggers(bind)
    try:
        with _sqlite_foreign_keys_disabled(bind):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("sevadar", recreate="always") as batch_op:
                    batch_op.add_column(column)
            else:
                op.add_column("sevadar", column)
    finally:
        _restore_rebuild_triggers(bind)
