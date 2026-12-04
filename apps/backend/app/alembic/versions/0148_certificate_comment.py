"""Add a free-text comment to sevadar certificates.

The comment classifies a certificate or licence further (for example the class
held on a Heavy Vehicle licence) without needing a separate type per class.

Revision ID: 0148_certificate_comment
Revises: 0147_check_in_active_seva_rule
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0148_certificate_comment"
down_revision = "0147_check_in_active_seva_rule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sevadar_certificate", sa.Column("comment", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("sevadar_certificate", "comment")
