"""Add skill, sevadar_skill, certificate_type, sevadar_certificate tables.

Revision ID: 0003_skills_certs
Revises: 0002_sevadar_availability
Create Date: 2026-06-05
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_skills_certs"
down_revision = "0002_sevadar_availability"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)


def upgrade() -> None:
    # skill
    op.create_table(
        "skill",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("category", sa.String(50), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_skill_code"),
    )
    op.create_index("ix_skill_code", "skill", ["code"])

    # sevadar_skill
    op.create_table(
        "sevadar_skill",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "sevadar_id",
            CHAR36,
            sa.ForeignKey("sevadar.id"),
            nullable=False,
        ),
        sa.Column(
            "skill_id",
            CHAR36,
            sa.ForeignKey("skill.id"),
            nullable=False,
        ),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("sevadar_id", "skill_id", name="uq_sevadar_skill"),
    )
    op.create_index("ix_sevadar_skill_sevadar_id", "sevadar_skill", ["sevadar_id"])
    op.create_index("ix_sevadar_skill_skill_id", "sevadar_skill", ["skill_id"])

    # certificate_type
    op.create_table(
        "certificate_type",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column(
            "requires_id_number",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "requires_expiry",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "show_on_report",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    # sevadar_certificate
    op.create_table(
        "sevadar_certificate",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "sevadar_id",
            CHAR36,
            sa.ForeignKey("sevadar.id"),
            nullable=False,
        ),
        sa.Column(
            "certificate_type_id",
            CHAR36,
            sa.ForeignKey("certificate_type.id"),
            nullable=False,
        ),
        sa.Column("id_number", sa.String(100), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("document_url", sa.String(500), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_sevadar_certificate_sevadar_id", "sevadar_certificate", ["sevadar_id"]
    )
    op.create_index(
        "ix_sevadar_certificate_certificate_type_id",
        "sevadar_certificate",
        ["certificate_type_id"],
    )


def downgrade() -> None:
    # Drop in FK-safe order (children first)
    op.drop_index(
        "ix_sevadar_certificate_certificate_type_id",
        table_name="sevadar_certificate",
    )
    op.drop_index(
        "ix_sevadar_certificate_sevadar_id", table_name="sevadar_certificate"
    )
    op.drop_table("sevadar_certificate")

    op.drop_table("certificate_type")

    op.drop_index("ix_sevadar_skill_skill_id", table_name="sevadar_skill")
    op.drop_index("ix_sevadar_skill_sevadar_id", table_name="sevadar_skill")
    op.drop_table("sevadar_skill")

    op.drop_index("ix_skill_code", table_name="skill")
    op.drop_table("skill")
