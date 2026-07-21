"""Add certificate_type.is_active + a unique constraint on its name.

Existing rows all have distinct names (verified before writing this
migration), so the unique constraint is safe to add directly.

Revision ID: 0027_certificate_type_active
Revises: 0026_document_type_perm
Create Date: 2026-07-12
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_certificate_type_active"
down_revision = "0026_document_type_perm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "certificate_type",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    if bind.dialect.name == "sqlite":
        op.create_index("uq_certificate_type_name", "certificate_type", ["name"], unique=True)
    else:
        op.create_unique_constraint(
            "uq_certificate_type_name", "certificate_type", ["name"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.drop_index("uq_certificate_type_name", table_name="certificate_type")
    else:
        op.drop_constraint(
            "uq_certificate_type_name", "certificate_type", type_="unique"
        )
    op.drop_column("certificate_type", "is_active")
