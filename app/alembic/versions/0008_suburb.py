"""Create the suburb reference table.

Backs the state-scoped suburb dropdown on member forms. Seeded from the legacy
configmgmt_address list via scripts/seed_suburbs.py.

Revision ID: 0008_suburb
Revises: 0007_seed_roles_permissions
Create Date: 2026-06-08
"""

from alembic import op

revision = "0008_suburb"
down_revision = "0007_seed_roles_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE suburb ("
        " id CHAR(36) NOT NULL PRIMARY KEY,"
        " name VARCHAR(100) NOT NULL,"
        " state ENUM('NSW','VIC','WA','SA','QLD','ACT','TAS','NT') NOT NULL,"
        " postcode VARCHAR(4) NULL,"
        " created_by CHAR(36) NULL,"
        " created_at DATETIME NOT NULL,"
        " updated_by CHAR(36) NULL,"
        " updated_at DATETIME NOT NULL,"
        " INDEX ix_suburb_state (state),"
        " INDEX ix_suburb_name (name),"
        " UNIQUE KEY uq_suburb_name_state (name, state)"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
    )


def downgrade() -> None:
    op.execute("DROP TABLE suburb")
