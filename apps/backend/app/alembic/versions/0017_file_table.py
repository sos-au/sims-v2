"""create file table + member.photo_file_id

Revision ID: 0017_file_table
Revises: 0016_waitlist_removed_at
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_file_table"
down_revision = "0016_waitlist_removed_at"
branch_labels = None
depends_on = None

C36 = sa.String(36)


def upgrade() -> None:
    bind = op.get_bind()
    op.create_table(
        "file",
        sa.Column("id", C36, primary_key=True),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("document_type", sa.String(40), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=True),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checksum", sa.String(64), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", C36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", C36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        # Pin charset/collation to match `member` (utf8mb4_0900_ai_ci). Without this
        # the table inherits the server default, which on some MySQL servers (e.g.
        # Azure) is utf8mb3 — breaking the photo_file_id FK with a collation mismatch.
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_file_entity", "file", ["entity_type", "entity_id", "document_type"])

    # Member's current profile photo -> file.id
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("member") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "photo_file_id",
                    C36,
                    sa.ForeignKey("file.id", ondelete="SET NULL", name="fk_member_photo_file"),
                    nullable=True,
                )
            )
            batch_op.create_index("ix_member_photo_file_id", ["photo_file_id"])
    else:
        op.add_column("member", sa.Column("photo_file_id", C36, nullable=True))
        op.create_index("ix_member_photo_file_id", "member", ["photo_file_id"])
        op.create_foreign_key(
            "fk_member_photo_file",
            "member",
            "file",
            ["photo_file_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("member") as batch_op:
            batch_op.drop_index("ix_member_photo_file_id")
            batch_op.drop_column("photo_file_id")
    else:
        op.drop_constraint("fk_member_photo_file", "member", type_="foreignkey")
        op.drop_index("ix_member_photo_file_id", "member")
        op.drop_column("member", "photo_file_id")
    op.drop_index("ix_file_entity", "file")
    op.drop_table("file")
