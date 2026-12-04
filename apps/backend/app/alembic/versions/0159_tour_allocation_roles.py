"""Record the role planned for each placement and the role actually applied on each day."""

from contextlib import nullcontext

import sqlalchemy as sa
from alembic import op

revision = "0159_tour_allocation_roles"
down_revision = "0158_tour_event_seva_days"
branch_labels = None
depends_on = None

DRAFT = "tour_eoi_allocation"
DAY = "tour_event_seva_day"
PLANNER_ROLES = ("SEVADAR", "HEAD_SEVADAR", "SECOND_INCHARGE")
# Frozen to this revision: 0158 could reuse an existing Seva of any of these roles.
SEVA_ROLES = PLANNER_ROLES + (
    "RELIEF_SEVADAR",
    "ASSISTANT_SECRETARY",
    "TREASURER",
    "CONVENOR",
    "SECRETARY",
    "NATIONAL_TREASURER",
    "CHAIRMAN",
    "REPRESENTATIVE",
    "THIRD_INCHARGE",
    "SECONDARY",
    "SECONDARY_BEFORE",
    "SECONDARY_AFTER",
)


def _add_role(table: str, constraint: str, values: tuple[str, ...]) -> None:
    ident = op.get_context().dialect.identifier_preparer.quote("role")
    choices = ", ".join(f"'{value}'" for value in values)
    op.add_column(
        table,
        sa.Column(
            "role",
            sa.String(32),
            sa.CheckConstraint(f"{ident} IN ({choices})", name=constraint),
            nullable=False,
            server_default="SEVADAR",
        ),
    )


def upgrade() -> None:
    bind = op.get_bind()
    days = sa.table(DAY, sa.column("seva_id"), sa.column("role"))
    sevas = sa.table("seva", sa.column("id"), sa.column("role"))
    with bind.begin_nested() if bind.dialect.name == "sqlite" else nullcontext():
        # Never silently relabel an unrecognised/orphaned linked role. Fail before DDL.
        if bind.execute(
            sa.select(1)
            .select_from(days.outerjoin(sevas, days.c.seva_id == sevas.c.id))
            .where(
                days.c.seva_id.is_not(None),
                sevas.c.role.is_(None) | sevas.c.role.not_in(SEVA_ROLES),
            )
            .limit(1)
        ).first():
            raise RuntimeError(
                "Review unknown or missing linked event seva roles before upgrading."
            )
        _add_role(DRAFT, "ck_tour_alloc_role", PLANNER_ROLES)
        _add_role(DAY, "ck_tour_day_role", SEVA_ROLES)
        recorded_role = (
            sa.select(sevas.c.role).where(sevas.c.id == days.c.seva_id).scalar_subquery()
        )
        bind.execute(days.update().where(days.c.seva_id.is_not(None)).values(role=recorded_role))


def downgrade() -> None:
    bind = op.get_bind()
    drafts = sa.table(DRAFT, sa.column("role"))
    days = sa.table(DAY, sa.column("seva_id"), sa.column("role"))
    sevas = sa.table("seva", sa.column("id"), sa.column("role"))
    with bind.begin_nested() if bind.dialect.name == "sqlite" else nullcontext():
        draft_has_role = bind.execute(
            sa.select(1).where(drafts.c.role != "SEVADAR").limit(1)
        ).first()
        # A linked historical role can be reconstructed on re-upgrade only when
        # the underlying Seva still has that role. Never lose a guest's role.
        nonrecoverable_day = bind.execute(
            sa.select(1)
            .select_from(days.outerjoin(sevas, days.c.seva_id == sevas.c.id))
            .where(
                (days.c.seva_id.is_(None) & (days.c.role != "SEVADAR"))
                | (
                    days.c.seva_id.is_not(None)
                    & (
                        sevas.c.role.is_(None)
                        | (sa.cast(sevas.c.role, sa.String(32)) != days.c.role)
                    )
                )
            )
            .limit(1)
        ).first()
        if draft_has_role or nonrecoverable_day:
            raise RuntimeError("Cannot discard recorded tour roles. Restore a pre-upgrade backup.")
        for table, check in ((DAY, "ck_tour_day_role"), (DRAFT, "ck_tour_alloc_role")):
            if bind.dialect.name == "mysql":
                op.drop_constraint(check, table, type_="check")
            op.drop_column(table, "role")
