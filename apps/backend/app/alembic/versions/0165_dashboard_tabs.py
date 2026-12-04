"""Add dashboard_tab and dashboard_card.tab_id (Custom Reports redesign).

Every existing card gets its own tab named after its saved query, at the
card's current position within the dashboard (README migration rule).

Revision ID: 0165_dashboard_tabs
Revises: 0164_reports_dashboard
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0165_dashboard_tabs"
down_revision = "0164_reports_dashboard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_tab",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "dashboard_id",
            sa.String(36),
            sa.ForeignKey("dashboard.id"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("position", sa.Integer, nullable=False, default=0),
        sa.Column("created_by", sa.String(36), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_by", sa.String(36), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    with op.batch_alter_table("dashboard_card") as batch:
        batch.add_column(
            sa.Column(
                "tab_id",
                sa.String(36),
                sa.ForeignKey("dashboard_tab.id", name="fk_dashboard_card_tab_id"),
                nullable=True,
                index=True,
            )
        )

    # One tab per existing card, named after the card's saved query.
    conn = op.get_bind()
    cards = conn.execute(
        sa.text(
            "SELECT c.id, c.dashboard_id, q.name AS query_name "
            "FROM dashboard_card c JOIN saved_query q ON q.id = c.saved_query_id "
            "ORDER BY c.dashboard_id, c.position, c.created_at, c.id"
        )
    ).fetchall()
    now = conn.execute(sa.text("SELECT CURRENT_TIMESTAMP")).scalar()
    positions: dict[str, int] = {}
    for card_id, dashboard_id, query_name in cards:
        position = positions.get(dashboard_id, 0)
        positions[dashboard_id] = position + 1
        raw_tab_id = conn.execute(sa.text("SELECT lower(hex(randomblob(16)))")).scalar()
        assert raw_tab_id is not None
        tab_id = str(raw_tab_id)
        # Build a uuid-shaped id (version nibble left as-is; ids are opaque).
        tab_id = f"{tab_id[0:8]}-{tab_id[8:12]}-{tab_id[12:16]}-{tab_id[16:20]}-{tab_id[20:32]}"
        conn.execute(
            sa.text(
                "INSERT INTO dashboard_tab "
                "(id, dashboard_id, name, position, created_by, created_at, "
                "updated_by, updated_at) "
                "VALUES (:id, :dashboard_id, :name, :position, NULL, :now, NULL, :now)"
            ),
            {
                "id": tab_id,
                "dashboard_id": dashboard_id,
                "name": (query_name or "Card")[:120],
                "position": position,
                "now": now,
            },
        )
        conn.execute(
            sa.text("UPDATE dashboard_card SET tab_id = :tab_id WHERE id = :id"),
            {"tab_id": tab_id, "id": card_id},
        )

    with op.batch_alter_table("dashboard_card") as batch:
        batch.alter_column("tab_id", nullable=False)


def downgrade() -> None:
    # The upgrade's table rebuild can leave the tab_id index under a temporary name,
    # so drop whichever index covers the column before the column goes.
    for index in sa.inspect(op.get_bind()).get_indexes("dashboard_card"):
        if index["column_names"] == ["tab_id"] and index["name"]:
            op.drop_index(index["name"], table_name="dashboard_card")
    with op.batch_alter_table("dashboard_card") as batch:
        batch.drop_constraint("fk_dashboard_card_tab_id", type_="foreignkey")
        batch.drop_column("tab_id")
    op.drop_table("dashboard_tab")
