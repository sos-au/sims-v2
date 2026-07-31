"""Add typed audit event contract fields.

Revision ID: 0037_audit_event_contract
Revises: 0036_site_scope_foundation
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0037_audit_event_contract"
down_revision = "0036_site_scope_foundation"
branch_labels = None
depends_on = None

_SENSITIVE_MARKERS = (
    "password",
    "token",
    "secret",
    "credential",
    "payload",
    "qr",
    "api_key",
    "api_secret",
    "session_id",
    "request_body",
    "raw_",
    "file_content",
    "private_key",
)


def _normalise_field(field: str | None) -> str:
    acronym_case = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", field or "")
    camel_case = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", acronym_case)
    return re.sub(r"[^a-z0-9]+", "_", camel_case.lower()).strip("_")


def _scrub_legacy_values(bind) -> None:
    rows = bind.execute(sa.text("SELECT id, field, old_value, new_value FROM audit_log"))
    while batch := rows.fetchmany(500):
        updates = []
        for row in batch:
            field = _normalise_field(row.field)
            sensitive = not field or any(marker in field for marker in _SENSITIVE_MARKERS)
            old_value = (
                "[REDACTED]"
                if sensitive and row.old_value is not None
                else row.old_value[:500]
                if row.old_value is not None
                else None
            )
            new_value = (
                "[REDACTED]"
                if sensitive and row.new_value is not None
                else row.new_value[:500]
                if row.new_value is not None
                else None
            )
            updates.append(
                {
                    "id": row.id,
                    "old_value": old_value,
                    "new_value": new_value,
                    "policy": "legacy-redacted-v1" if sensitive else "legacy-bounded-v1",
                }
            )
        if updates:
            bind.execute(
                sa.text(
                    "UPDATE audit_log SET old_value = :old_value, new_value = :new_value, "
                    "redaction_policy = :policy WHERE id = :id"
                ),
                updates,
            )


def upgrade() -> None:
    op.add_column(
        "audit_log",
        sa.Column("event_class", sa.String(32), nullable=False, server_default="DOMAIN_CHANGE"),
    )
    op.add_column(
        "audit_log", sa.Column("source", sa.String(32), nullable=False, server_default="UNKNOWN")
    )
    op.add_column(
        "audit_log", sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1")
    )
    op.add_column("audit_log", sa.Column("correlation_id", sa.String(64), nullable=True))
    op.add_column("audit_log", sa.Column("reason", sa.String(500), nullable=True))
    op.add_column("audit_log", sa.Column("subject_version", sa.Integer(), nullable=True))
    op.add_column(
        "audit_log",
        sa.Column("redaction_policy", sa.String(32), nullable=False, server_default="default-v1"),
    )
    op.create_index("ix_audit_log_correlation_id", "audit_log", ["correlation_id"])

    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE audit_log SET source = 'UNKNOWN', redaction_policy = 'legacy-unknown-v1', "
            "schema_version = 1"
        )
    )
    _scrub_legacy_values(bind)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text(
            "SELECT 1 FROM audit_log WHERE schema_version <> 1 "
            "OR event_class <> 'DOMAIN_CHANGE' OR source <> 'API' "
            "OR correlation_id IS NOT NULL OR reason IS NOT NULL "
            "OR subject_version IS NOT NULL OR redaction_policy <> 'default-v1' LIMIT 1"
        )
    ).first():
        raise RuntimeError("Cannot downgrade audit event contract without losing event metadata")
    op.drop_index("ix_audit_log_correlation_id", table_name="audit_log")
    op.drop_column("audit_log", "redaction_policy")
    op.drop_column("audit_log", "subject_version")
    op.drop_column("audit_log", "reason")
    op.drop_column("audit_log", "correlation_id")
    op.drop_column("audit_log", "source")
    op.drop_column("audit_log", "schema_version")
    op.drop_column("audit_log", "event_class")
