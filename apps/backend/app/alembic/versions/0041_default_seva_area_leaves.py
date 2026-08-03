"""Decision 029: backfill default assignable leaves under terminal depth-1 areas.

Revision ID: 0041_default_seva_area_leaves
Revises: 0040_seva_demand
"""

from alembic import op
from sqlmodel import Session

from app.services.seva_area_taxonomy import backfill_default_leaves

revision = "0041_default_seva_area_leaves"
down_revision = "0040_seva_demand"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    with Session(bind) as session:
        backfill_default_leaves(session, actor_id=None)


def downgrade() -> None:
    # Leaves may already be referenced; do not auto-delete.
    pass
