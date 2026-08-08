"""Add approved centre-scoped ID-card output templates.

Revision ID: 0087_id_card_templates
Revises: 0086_check_in_policy_permission
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0087_id_card_templates"
down_revision = "0086_check_in_policy_permission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "id_card_template",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("template_key", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("sos_label", sa.String(length=64), nullable=False),
        sa.Column("return_address_label", sa.String(length=128), nullable=False),
        sa.Column("badgy_barcode_template", sa.String(length=255), nullable=False),
        sa.Column("badgy_local_root", sa.String(length=255), nullable=False),
        sa.Column("card_id_column", sa.String(length=16), nullable=False),
        sa.Column("is_approved", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=True),
        sa.Column("approved_by", sa.String(length=36), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "centre_id",
            "template_key",
            "version",
            name="uq_id_card_template_centre_key_version",
        ),
        sa.UniqueConstraint("id", "centre_id", name="uq_id_card_template_id_centre"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_id_card_template_centre_id", "id_card_template", ["centre_id"])
    op.create_index("ix_id_card_template_template_key", "id_card_template", ["template_key"])
    op.create_index("ix_id_card_template_is_approved", "id_card_template", ["is_approved"])
    op.create_index("ix_id_card_template_is_active", "id_card_template", ["is_active"])

    now = datetime.now(UTC)
    bind = op.get_bind()
    sqlite_foreign_keys_disabled = bind.dialect.name == "sqlite"
    if sqlite_foreign_keys_disabled:
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    try:
        with op.batch_alter_table("id_card_batch") as batch_op:
            batch_op.add_column(sa.Column("template_id", sa.String(length=36), nullable=True))
            batch_op.add_column(sa.Column("template_version", sa.String(length=32), nullable=True))
            batch_op.add_column(sa.Column("template_hash", sa.String(length=64), nullable=True))
            batch_op.add_column(sa.Column("selection_snapshot", sa.Text(), nullable=True))
            batch_op.create_index("ix_id_card_batch_template_id", ["template_id"])
            batch_op.create_foreign_key(
                "fk_id_card_batch_template_centre",
                "id_card_template",
                ["template_id", "centre_id"],
                ["id", "centre_id"],
            )

        with op.batch_alter_table("id_card_batch_item") as batch_op:
            batch_op.add_column(
                sa.Column("qr_token_ciphertext", sa.String(length=512), nullable=True)
            )

        centres = bind.execute(sa.text("SELECT id FROM centre")).fetchall()
        template = sa.table(
            "id_card_template",
            sa.column("id", sa.String(36)),
            sa.column("created_at", sa.DateTime()),
            sa.column("updated_at", sa.DateTime()),
            sa.column("owner_user_id", sa.String(36)),
            sa.column("approved_by", sa.String(36)),
            sa.column("approved_at", sa.DateTime()),
            sa.column("centre_id", sa.String(36)),
            sa.column("template_key", sa.String(64)),
            sa.column("version", sa.String(32)),
            sa.column("sos_label", sa.String(64)),
            sa.column("return_address_label", sa.String(128)),
            sa.column("badgy_barcode_template", sa.String(255)),
            sa.column("badgy_local_root", sa.String(255)),
            sa.column("card_id_column", sa.String(16)),
            sa.column("is_approved", sa.Boolean()),
            sa.column("is_active", sa.Boolean()),
        )
        for (centre_id,) in centres:
            bind.execute(
                template.insert().values(
                    id=str(uuid.uuid7()),
                    created_at=now,
                    updated_at=now,
                    owner_user_id="system-migration",
                    approved_by="system-migration",
                    approved_at=now,
                    centre_id=centre_id,
                    template_key="PERMANENT",
                    version="v1",
                    sos_label="SOS",
                    return_address_label="If lost/found, please return to:",
                    badgy_barcode_template="{token}",
                    badgy_local_root=r"C:\SIMS-CardPrint",
                    card_id_column="Text5",
                    is_approved=True,
                    is_active=True,
                )
            )
        bind.execute(
            sa.text(
                "UPDATE id_card_batch SET template_version = 'legacy-unversioned' "
                "WHERE template_version IS NULL"
            )
        )
    finally:
        if sqlite_foreign_keys_disabled:
            bind.exec_driver_sql("PRAGMA foreign_keys = ON")


def downgrade() -> None:
    with op.batch_alter_table("id_card_batch_item") as batch_op:
        batch_op.drop_column("qr_token_ciphertext")
    with op.batch_alter_table("id_card_batch") as batch_op:
        batch_op.drop_constraint("fk_id_card_batch_template_centre", type_="foreignkey")
        batch_op.drop_index("ix_id_card_batch_template_id")
        batch_op.drop_column("template_hash")
        batch_op.drop_column("template_version")
        batch_op.drop_column("selection_snapshot")
        batch_op.drop_column("template_id")
    op.drop_table("id_card_template")
