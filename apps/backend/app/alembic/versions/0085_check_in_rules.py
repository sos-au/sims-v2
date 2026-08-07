"""Add centre-scoped check-in gate rules.

Revision ID: 0085_check_in_rules
Revises: 0084_certificate_evidence_file
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0085_check_in_rules"
down_revision = "0084_certificate_evidence_file"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "check_in_rule",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("rule_type", sa.String(length=40), nullable=False),
        sa.Column("certificate_type_id", sa.String(length=36), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["certificate_type_id"], ["certificate_type.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_check_in_rule_centre_id", "check_in_rule", ["centre_id"])
    op.create_index("ix_check_in_rule_rule_type", "check_in_rule", ["rule_type"])
    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        op.add_column(
            "check_in_rule",
            sa.Column(
                "unique_rule_key",
                sa.String(length=150),
                sa.Computed(
                    "CASE WHEN rule_type = 'REQUIRED_TOUR_ASSIGNMENT' "
                    "THEN CONCAT(centre_id, ':TOUR') "
                    "ELSE CONCAT(centre_id, ':CERT:', certificate_type_id) END",
                    persisted=True,
                ),
                nullable=True,
            ),
        )
        op.create_index(
            "uq_check_in_rule_unique_key",
            "check_in_rule",
            ["unique_rule_key"],
            unique=True,
        )
    else:
        predicate = "rule_type = 'REQUIRED_TOUR_ASSIGNMENT'"
        op.create_index(
            "uq_check_in_rule_tour",
            "check_in_rule",
            ["centre_id"],
            unique=True,
            sqlite_where=sa.text(predicate),
            postgresql_where=sa.text(predicate),
        )
        predicate = "rule_type = 'REQUIRED_CERTIFICATE'"
        op.create_index(
            "uq_check_in_rule_certificate",
            "check_in_rule",
            ["centre_id", "certificate_type_id"],
            unique=True,
            sqlite_where=sa.text(predicate),
            postgresql_where=sa.text(predicate),
        )
    if bind.dialect.name == "sqlite":
        op.execute(
            "CREATE TRIGGER IF NOT EXISTS trg_check_in_rule_updated_at "
            "AFTER UPDATE ON check_in_rule FOR EACH ROW "
            "WHEN NEW.updated_at = OLD.updated_at BEGIN "
            "UPDATE check_in_rule SET updated_at = STRFTIME('%Y-%m-%d %H:%M:%f', 'now') "
            "WHERE id = NEW.id; END"
        )
    elif bind.dialect.name == "mysql":
        op.execute("DROP TRIGGER IF EXISTS trg_check_in_rule_updated_at")
        op.execute(
            "CREATE TRIGGER trg_check_in_rule_updated_at BEFORE UPDATE ON check_in_rule "
            "FOR EACH ROW BEGIN IF NEW.updated_at = OLD.updated_at THEN "
            "SET NEW.updated_at = UTC_TIMESTAMP(6); END IF; END"
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_check_in_rule_updated_at")
        op.drop_index("uq_check_in_rule_certificate", table_name="check_in_rule")
        op.drop_index("uq_check_in_rule_tour", table_name="check_in_rule")
    elif bind.dialect.name == "mysql":
        op.execute("DROP TRIGGER IF EXISTS trg_check_in_rule_updated_at")
        op.drop_index("uq_check_in_rule_unique_key", table_name="check_in_rule")
        op.drop_column("check_in_rule", "unique_rule_key")
    else:
        op.drop_index("uq_check_in_rule_certificate", table_name="check_in_rule")
        op.drop_index("uq_check_in_rule_tour", table_name="check_in_rule")
    op.drop_index("ix_check_in_rule_rule_type", table_name="check_in_rule")
    op.drop_index("ix_check_in_rule_centre_id", table_name="check_in_rule")
    op.drop_table("check_in_rule")
