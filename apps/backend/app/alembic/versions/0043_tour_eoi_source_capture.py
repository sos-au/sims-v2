"""Add signed Tour EOI source registration and bundle receipts.

Revision ID: 0043_tour_eoi_source_capture
Revises: 0042_tour_cycle_foundation
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0043_tour_eoi_source_capture"
down_revision = "0042_tour_cycle_foundation"
branch_labels = None
depends_on = None


def _updated_at_trigger(table: str, add: bool) -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    trigger = f"trg_{table}_updated_at"
    if dialect == "sqlite":
        if add:
            op.execute(
                f'CREATE TRIGGER IF NOT EXISTS "{trigger}" AFTER UPDATE ON "{table}" '
                'FOR EACH ROW WHEN NEW."updated_at" = OLD."updated_at" BEGIN '
                f"UPDATE \"{table}\" SET \"updated_at\" = STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
                'WHERE "id" = NEW."id"; END'
            )
        else:
            op.execute(f'DROP TRIGGER IF EXISTS "{trigger}"')
        return
    if dialect == "mysql":
        op.execute(f"DROP TRIGGER IF EXISTS `{trigger}`")
        if add:
            op.execute(
                f"CREATE TRIGGER `{trigger}` BEFORE UPDATE ON `{table}` FOR EACH ROW BEGIN "
                "IF NEW.`updated_at` = OLD.`updated_at` THEN "
                "SET NEW.`updated_at` = UTC_TIMESTAMP(6); END IF; END"
            )
        return
    raise RuntimeError(f"Tour EOI timestamp integrity is not implemented for {dialect}")


def upgrade() -> None:
    op.create_table(
        "tour_eoi_source",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("cycle_id", sa.String(length=36), nullable=False),
        sa.Column("issuer_namespace", sa.String(length=100), nullable=False),
        sa.Column("form_namespace", sa.String(length=100), nullable=False),
        sa.Column("key_id", sa.String(length=100), nullable=False),
        sa.Column("algorithm", sa.String(length=20), server_default="Ed25519", nullable=False),
        sa.Column(
            "canonicalisation_version",
            sa.String(length=20),
            server_default="RFC8785-1",
            nullable=False,
        ),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_staged_sequence", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_staged_hash", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(["cycle_id"], ["tour_cycle.id"]),
        sa.CheckConstraint(
            "last_staged_sequence >= 0 AND last_staged_sequence <= 2147483647",
            name="ck_tour_eoi_source_sequence",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "cycle_id",
            "issuer_namespace",
            "form_namespace",
            name="uq_tour_eoi_source_identity",
        ),
        sa.UniqueConstraint("id", "cycle_id", name="uq_tour_eoi_source_id_cycle"),
    )
    op.create_index("ix_tour_eoi_source_cycle", "tour_eoi_source", ["cycle_id"])
    op.create_table(
        "tour_eoi_bundle",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("cycle_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("bundle_id", sa.String(length=128), nullable=False),
        sa.Column("source_sequence", sa.Integer(), nullable=False),
        sa.Column("previous_sequence", sa.Integer(), nullable=True),
        sa.Column("key_id", sa.String(length=100), nullable=False),
        sa.Column("algorithm", sa.String(length=20), nullable=False),
        sa.Column("public_key", sa.String(length=128), nullable=False),
        sa.Column(
            "canonicalisation_version",
            sa.String(length=20),
            server_default="RFC8785-1",
            nullable=False,
        ),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("envelope_sha256", sa.String(length=64), nullable=False),
        sa.Column("signature", sa.String(length=128), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.UniqueConstraint(
            "source_id",
            "bundle_id",
            "envelope_sha256",
            name="uq_tour_eoi_bundle_identity",
        ),
        sa.ForeignKeyConstraint(
            ["source_id", "cycle_id"],
            ["tour_eoi_source.id", "tour_eoi_source.cycle_id"],
            name="fk_tour_eoi_bundle_source_cycle",
        ),
        sa.CheckConstraint(
            "source_sequence >= 1 AND source_sequence <= 2147483647",
            name="ck_tour_eoi_bundle_sequence",
        ),
        sa.CheckConstraint(
            "previous_sequence IS NULL OR (previous_sequence >= 1 "
            "AND previous_sequence <= 2147483647)",
            name="ck_tour_eoi_bundle_previous_sequence",
        ),
        sa.CheckConstraint(
            "row_count >= 0 AND row_count <= 10000", name="ck_tour_eoi_bundle_row_count"
        ),
        sa.CheckConstraint(
            "byte_count >= 0 AND byte_count <= 2147483647",
            name="ck_tour_eoi_bundle_byte_count",
        ),
        sa.CheckConstraint(
            "status IN ('STAGED', 'QUARANTINED', 'SEQUENCE_GAP', 'CONFLICT')",
            name="ck_tour_eoi_bundle_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tour_eoi_bundle_source_sequence",
        "tour_eoi_bundle",
        ["source_id", "source_sequence"],
    )
    op.create_index("ix_tour_eoi_bundle_status", "tour_eoi_bundle", ["status"])
    _updated_at_trigger("tour_eoi_source", add=True)
    _updated_at_trigger("tour_eoi_bundle", add=True)


def downgrade() -> None:
    _updated_at_trigger("tour_eoi_bundle", add=False)
    _updated_at_trigger("tour_eoi_source", add=False)
    op.drop_index("ix_tour_eoi_bundle_status", table_name="tour_eoi_bundle")
    op.drop_index("ix_tour_eoi_bundle_source_sequence", table_name="tour_eoi_bundle")
    op.drop_table("tour_eoi_bundle")
    op.drop_index("ix_tour_eoi_source_cycle", table_name="tour_eoi_source")
    op.drop_table("tour_eoi_source")
