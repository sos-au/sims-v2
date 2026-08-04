"""Merge QR credential and identity/security migration branches.

Revision ID: 0057_merge_qr_and_security_heads
Revises: QR credential and security/availability heads
"""

revision = "0057_merge_qr_and_security_heads"
down_revision = ("0054_qr_credentials", "0056_drop_sevadar_availability")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Merge migration branches without changing schema state."""


def downgrade() -> None:
    """Restore parallel migration heads after merge downgrade."""
