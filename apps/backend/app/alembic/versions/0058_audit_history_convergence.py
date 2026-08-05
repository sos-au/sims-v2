"""Converge legacy audit_log action codes (Plan 10 Package 2).

Revision ID: 0058_audit_history_convergence
Revises: 0057_merge_qr_and_security_heads

Remaps unambiguous historical action strings onto the Package 0 catalog.
Does not invent actor, source, correlation, or reason. Unmapped rows remain
``legacy_unknown`` (source UNKNOWN / schema_version 1) for later packages.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.services.audit_history_convergence import (
    CONVERGED_SCHEMA_VERSION,
    apply_convergence_to_row,
)

revision = "0058_audit_history_convergence"
down_revision = "0057_merge_qr_and_security_heads"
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
            break
        for row in rows:
            updates = apply_convergence_to_row(
                entity_type=row.entity_type,
                action=row.action,
                field=row.field,
                event_class=row.event_class,
                schema_version=int(row.schema_version or 1),
            )
            if not updates:
                continue
            sets = ", ".join(f"{col} = :{col}" for col in updates)
            bind.execute(
                sa.text(f"UPDATE audit_log SET {sets} WHERE id = :id"),
                {**updates, "id": row.id},
            )
        last_id = rows[-1].id


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text("SELECT 1 FROM audit_log WHERE schema_version >= :ver LIMIT 1"),
        {"ver": CONVERGED_SCHEMA_VERSION},
    ).first():
        raise RuntimeError(
            "Cannot downgrade audit history convergence without reversing remapped actions"
        )
