"""Add immutable headshot derivative provenance.

Revision ID: 0038_headshot_derivatives
Revises: 0037_audit_event_contract
"""

import sqlalchemy as sa
from alembic import op

revision = "0038_headshot_derivatives"
down_revision = "0037_audit_event_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    source_column = sa.Column(
        "source_file_id",
        sa.String(36),
        nullable=True,
    )
    new_columns = (
        source_column,
        sa.Column("variant", sa.String(32), nullable=False, server_default="master"),
        sa.Column("image_width", sa.Integer(), nullable=True),
        sa.Column("image_height", sa.Integer(), nullable=True),
    )
    if bind.dialect.name == "sqlite":
        # Additive columns preserve existing member/sevadar_document FKs. SQLite
        # cannot rebuild file while those tables reference it.
        for column in new_columns:
            op.add_column("file", column)
        op.create_index("ix_file_source_variant", "file", ["source_file_id", "variant"])
        op.create_index(
            "uq_file_source_variant",
            "file",
            ["source_file_id", "variant"],
            unique=True,
        )
        op.execute(
            "CREATE TRIGGER trg_file_source_insert BEFORE INSERT ON file "
            "WHEN NEW.source_file_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM file WHERE id = NEW.source_file_id) "
            "BEGIN SELECT RAISE(ABORT, 'invalid file source'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_file_source_update BEFORE UPDATE OF "
            "source_file_id, variant ON file "
            "WHEN OLD.source_file_id IS NOT NEW.source_file_id OR OLD.variant IS NOT NEW.variant "
            "BEGIN SELECT RAISE(ABORT, 'file provenance is immutable'); END"
        )
        op.execute(
            "CREATE TRIGGER trg_file_source_delete BEFORE DELETE ON file "
            "WHEN EXISTS (SELECT 1 FROM file WHERE source_file_id = OLD.id) "
            "BEGIN SELECT RAISE(ABORT, 'file has derivatives'); END"
        )
    else:
        for column in new_columns:
            op.add_column("file", column)
        op.create_foreign_key(
            "fk_file_source_file",
            "file",
            "file",
            ["source_file_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_index("ix_file_source_variant", "file", ["source_file_id", "variant"])
        op.create_index(
            "uq_file_source_variant",
            "file",
            ["source_file_id", "variant"],
            unique=True,
        )
        op.execute(
            "CREATE TRIGGER trg_file_source_update BEFORE UPDATE ON file "
            "FOR EACH ROW "
            "BEGIN IF NOT (OLD.source_file_id <=> NEW.source_file_id) "
            "OR OLD.variant <> NEW.variant THEN "
            "SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'file provenance is immutable'; "
            "END IF; END"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER trg_file_source_delete")
        op.execute("DROP TRIGGER trg_file_source_update")
        op.execute("DROP TRIGGER trg_file_source_insert")
        op.drop_index("uq_file_source_variant", table_name="file")
        op.drop_index("ix_file_source_variant", table_name="file")
        op.drop_column(table_name="file", column_name="image_height")
        op.drop_column(table_name="file", column_name="image_width")
        op.drop_column(table_name="file", column_name="variant")
        op.drop_column(table_name="file", column_name="source_file_id")
    else:
        op.execute("DROP TRIGGER trg_file_source_update")
        op.drop_index("uq_file_source_variant", table_name="file")
        op.drop_index("ix_file_source_variant", table_name="file")
        op.drop_constraint("fk_file_source_file", "file", type_="foreignkey")
        op.drop_column(table_name="file", column_name="image_height")
        op.drop_column(table_name="file", column_name="image_width")
        op.drop_column(table_name="file", column_name="variant")
        op.drop_column(table_name="file", column_name="source_file_id")
