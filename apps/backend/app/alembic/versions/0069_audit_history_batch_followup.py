"""Re-run audit history convergence with bounded reads.

Revision ID: 0069_audit_history_batch_followup
Revises: 0068_audit_denial_coalesce
"""

from __future__ import annotations

from importlib import import_module

import sqlalchemy as sa
from alembic import op

apply_convergence_to_row = import_module(
    "app.alembic.versions.0058_audit_history_convergence"
).apply_convergence_to_row

revision = "0069_audit_history_batch_followup"
down_revision = "0068_audit_denial_coalesce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    last_id = ""
    while True:
        rows = bind.execute(
            sa.text(
                "SELECT id, entity_type, action, field, event_class, schema_version "
                "FROM audit_log WHERE id > :last_id ORDER BY id LIMIT :batch_size"
            ),
            {"last_id": last_id, "batch_size": 500},
        ).all()
        if not rows:
            return
        for row in rows:
            updates = apply_convergence_to_row(
                entity_type=row.entity_type,
                action=row.action,
                field=row.field,
                event_class=row.event_class,
                schema_version=int(row.schema_version or 1),
            )
            if updates:
                sets = ", ".join(f"{col} = :{col}" for col in updates)
                bind.execute(
                    sa.text(f"UPDATE audit_log SET {sets} WHERE id = :id"),
                    {**updates, "id": row.id},
                )
        last_id = rows[-1].id


def downgrade() -> None:
    pass
