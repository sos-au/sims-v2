"""Separate centre topology and scope Seva Area catalogues by parent centre."""

from __future__ import annotations

from importlib import import_module

from alembic import op
import sqlalchemy as sa

revision = "0116_centre_catalogue_scope"
down_revision = "0115_domain_contracts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    trigger_module = None
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0052_seva_assignment_integrity")
        trigger_module._drop_triggers(bind)
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        op.add_column(
            "centre",
            sa.Column("classification", sa.String(length=20), nullable=False, server_default="SATSANG"),
        )
        op.add_column("centre", sa.Column("hierarchy_role", sa.String(length=20), nullable=True))
        bind.execute(
            sa.text(
                "UPDATE centre SET hierarchy_role = CASE "
                "WHEN centre_type = 'SATELLITE' THEN 'SATELLITE' ELSE 'PARENT' END"
            )
        )
        op.drop_column("centre", "centre_type")
        with op.batch_alter_table("seva_area", recreate="always") as batch:
            batch.add_column(sa.Column("parent_centre_id", sa.String(length=36), nullable=True))
            batch.add_column(sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"))
            batch.drop_constraint("uq_seva_area_code", type_="unique")
            batch.create_unique_constraint("uq_seva_area_parent_code", ["parent_centre_id", "code"])
            batch.create_foreign_key("fk_seva_area_parent_centre", "centre", ["parent_centre_id"], ["id"])
        bind.execute(
            sa.text(
                "UPDATE seva_area SET parent_centre_id = "
                "(SELECT id FROM centre WHERE hierarchy_role = 'PARENT' ORDER BY id LIMIT 1)"
            )
        )
        with op.batch_alter_table("seva_area", recreate="always") as batch:
            batch.alter_column("parent_centre_id", nullable=False)
        if sqlite:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")
            assert trigger_module is not None
            trigger_module._create_sqlite_triggers()


    finally:
        if sqlite:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")
            assert trigger_module is not None
            trigger_module._drop_triggers(bind)
            trigger_module._create_sqlite_triggers()
def downgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    trigger_module = None
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0052_seva_assignment_integrity")
        trigger_module._drop_triggers(bind)
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        with op.batch_alter_table("seva_area", recreate="always") as batch:
            batch.drop_constraint("uq_seva_area_parent_code", type_="unique")
            batch.drop_constraint("fk_seva_area_parent_centre", type_="foreignkey")
            batch.create_unique_constraint("uq_seva_area_code", ["code"])
            batch.drop_column("sort_order")
            batch.drop_column("parent_centre_id")
        op.add_column(
            "centre",
            sa.Column("centre_type", sa.String(length=9), nullable=False, server_default="PARENT"),
        )
        bind.execute(
            sa.text(
                "UPDATE centre SET centre_type = CASE "
                "WHEN hierarchy_role = 'SATELLITE' THEN 'SATELLITE' ELSE 'PARENT' END"
            )
        )
        op.drop_column("centre", "classification")
        op.drop_column("centre", "hierarchy_role")
    finally:
        if sqlite:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")
            assert trigger_module is not None
            trigger_module._create_sqlite_triggers()
