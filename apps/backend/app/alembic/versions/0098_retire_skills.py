"""Drop retired skill catalog and sevadar-skill relation tables."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0098_retire_skills"
down_revision = "0097_induction_certificate_report_permissions"
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)
_RELATION_TABLE = "sevadar_skill"
_CATALOG_TABLE = "skill"
_INDEXES = (
    ("ix_sevadar_skill_skill_id", _RELATION_TABLE),
    ("ix_sevadar_skill_sevadar_id", _RELATION_TABLE),
    ("ix_skill_code", _CATALOG_TABLE),
)


def _has_table(bind, table_name: str) -> bool:
    return table_name in inspect(bind).get_table_names()


def _row_count(bind, table_name: str) -> int:
    return int(bind.execute(sa.text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one())


def _has_index(bind, table_name: str, index_name: str) -> bool:
    if not _has_table(bind, table_name):
        return False
    return any(index.get("name") == index_name for index in inspect(bind).get_indexes(table_name))


def upgrade() -> None:
    bind = op.get_bind()
    existing = [
        (table_name, _row_count(bind, table_name))
        for table_name in (_RELATION_TABLE, _CATALOG_TABLE)
        if _has_table(bind, table_name)
    ]
    populated = [(table_name, count) for table_name, count in existing if count]
    if populated:
        details = ", ".join(f"{table}={count}" for table, count in populated)
        raise RuntimeError(
            "Cannot retire skill tables: "
            f"{details} row(s) require explicit disposal before migration"
        )

    for index_name, table_name in _INDEXES:
        if _has_index(bind, table_name, index_name):
            op.drop_index(index_name, table_name=table_name)
    for table_name in (_RELATION_TABLE, _CATALOG_TABLE):
        if _has_table(bind, table_name):
            op.drop_table(table_name)


def downgrade() -> None:
    """Recreate empty archive tables without restoring operational writers."""
    bind = op.get_bind()
    if not _has_table(bind, _CATALOG_TABLE):
        op.create_table(
            _CATALOG_TABLE,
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
        op.create_index("ix_skill_code", _CATALOG_TABLE, ["code"])
    if not _has_table(bind, _RELATION_TABLE):
        op.create_table(
            _RELATION_TABLE,
            sa.Column("id", CHAR36, primary_key=True),
            sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
            sa.Column("skill_id", CHAR36, sa.ForeignKey("skill.id"), nullable=False),
            sa.Column("created_by", CHAR36, nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_by", CHAR36, nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("sevadar_id", "skill_id", name="uq_sevadar_skill"),
        )
        op.create_index("ix_sevadar_skill_sevadar_id", _RELATION_TABLE, ["sevadar_id"])
        op.create_index("ix_sevadar_skill_skill_id", _RELATION_TABLE, ["skill_id"])
