"""Add proposed_role to rotation_proposal.

Lets the rotation capture each sevadar's role in their proposed placement —
Head Sevadar (LEAD) / Second Incharge (ASSISTANT_COORDINATOR) / Coordinator /
Sevadar. Same enum values as seva.role.

Revision ID: 0014_proposal_role
Revises: 0013_rotation_leave_planned
Create Date: 2026-06-08
"""

import sqlalchemy as sa
from alembic import op

revision = "0014_proposal_role"
down_revision = "0013_rotation_leave_planned"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rotation_proposal",
        sa.Column(
            "proposed_role",
            sa.Enum("SEVADAR", "COORDINATOR", "ASSISTANT_COORDINATOR", "LEAD", name="sevarole"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("rotation_proposal", "proposed_role")
