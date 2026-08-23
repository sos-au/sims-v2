"""Merge certificate verification and role integrity migration heads."""

from __future__ import annotations

revision = "0114_merge_certificate_and_role_heads"
down_revision = ("0110_certificate_manual_verification", "0113_role_history_integrity")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
