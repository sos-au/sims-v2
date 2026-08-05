"""Bound MFA assurance and enforce one active TOTP factor per user.

Revision ID: 0060_auth_assurance_hardening
Revises: 0059_audit_append_only
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0060_auth_assurance_hardening"
down_revision = "0059_audit_append_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "auth_session",
        sa.Column("assurance_expires_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_auth_session_assurance_expires_at",
        "auth_session",
        ["assurance_expires_at"],
    )
    op.add_column(
        "auth_session",
        sa.Column("mfa_attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "auth_session",
        sa.Column("mfa_locked_until", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_auth_session_mfa_locked_until", "auth_session", ["mfa_locked_until"])
    op.add_column(
        "mfa_factor",
        sa.Column("active_key", sa.String(36), nullable=True),
    )
    duplicate = bind.execute(
        sa.text(
            "SELECT user_id FROM mfa_factor "
            "WHERE confirmed_at IS NOT NULL AND disabled_at IS NULL "
            "GROUP BY user_id HAVING COUNT(*) > 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            f"Cannot enforce one active MFA factor; user {duplicate[0]} needs reconciliation"
        )
    bind.execute(
        sa.text(
            "UPDATE mfa_factor SET active_key = user_id "
            "WHERE confirmed_at IS NOT NULL AND disabled_at IS NULL"
        )
    )
    op.create_index("uq_mfa_factor_active_key", "mfa_factor", ["active_key"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_mfa_factor_active_key", table_name="mfa_factor")
    op.drop_column("mfa_factor", "active_key")
    op.drop_index("ix_auth_session_mfa_locked_until", table_name="auth_session")
    op.drop_column("auth_session", "mfa_locked_until")
    op.drop_column("auth_session", "mfa_attempt_count")
    op.drop_index("ix_auth_session_assurance_expires_at", table_name="auth_session")
    op.drop_column("auth_session", "assurance_expires_at")
