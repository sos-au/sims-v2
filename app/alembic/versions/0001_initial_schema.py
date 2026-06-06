"""Initial schema — all SIMS tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-06-05
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

CHAR36 = sa.String(36)
VARCHAR20 = sa.String(20)
VARCHAR30 = sa.String(30)
VARCHAR50 = sa.String(50)
VARCHAR64 = sa.String(64)
VARCHAR100 = sa.String(100)
VARCHAR200 = sa.String(200)
VARCHAR255 = sa.String(255)
CHAR4 = sa.String(4)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # centre
    # ------------------------------------------------------------------
    op.create_table(
        "centre",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("code", sa.String(10), nullable=False),
        sa.Column(
            "state",
            sa.Enum("NSW", "VIC", "WA", "SA", "QLD", "ACT", "TAS", "NT", name="australianstate"),
            nullable=True,
        ),
        sa.Column("street_address", VARCHAR255, nullable=True),
        sa.Column("suburb", VARCHAR100, nullable=True),
        sa.Column("postcode", CHAR4, nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_centre_code"),
    )
    op.create_index("ix_centre_code", "centre", ["code"])

    # ------------------------------------------------------------------
    # user
    # ------------------------------------------------------------------
    op.create_table(
        "user",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("clerk_user_id", VARCHAR64, nullable=False),
        sa.Column("email", VARCHAR255, nullable=False),
        sa.Column("first_name", VARCHAR100, nullable=True),
        sa.Column("last_name", VARCHAR100, nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("clerk_user_id", name="uq_user_clerk_user_id"),
        sa.UniqueConstraint("email", name="uq_user_email"),
    )
    op.create_index("ix_user_clerk_user_id", "user", ["clerk_user_id"])
    op.create_index("ix_user_email", "user", ["email"])

    # ------------------------------------------------------------------
    # role
    # ------------------------------------------------------------------
    op.create_table(
        "role",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_national", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    # ------------------------------------------------------------------
    # permission
    # ------------------------------------------------------------------
    op.create_table(
        "permission",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("code", VARCHAR100, nullable=False),
        sa.Column("module", VARCHAR50, nullable=False),
        sa.Column("description", VARCHAR255, nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_permission_code"),
    )
    op.create_index("ix_permission_code", "permission", ["code"])

    # ------------------------------------------------------------------
    # role_permission
    # ------------------------------------------------------------------
    op.create_table(
        "role_permission",
        sa.Column("role_id", CHAR36, sa.ForeignKey("role.id"), primary_key=True, nullable=False),
        sa.Column(
            "permission_id",
            CHAR36,
            sa.ForeignKey("permission.id"),
            primary_key=True,
            nullable=False,
        ),
    )

    # ------------------------------------------------------------------
    # user_centre_role
    # ------------------------------------------------------------------
    op.create_table(
        "user_centre_role",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("user_id", CHAR36, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("role_id", CHAR36, sa.ForeignKey("role.id"), nullable=False),
        sa.Column("granted_at", sa.DateTime(), nullable=False),
        sa.Column("granted_by", CHAR36, sa.ForeignKey("user.id"), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "centre_id", "role_id", name="uq_user_centre_role"),
    )
    op.create_index("ix_user_centre_role_user_id", "user_centre_role", ["user_id"])
    op.create_index("ix_user_centre_role_centre_id", "user_centre_role", ["centre_id"])

    # ------------------------------------------------------------------
    # member
    # ------------------------------------------------------------------
    op.create_table(
        "member",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("first_name", VARCHAR100, nullable=True),
        sa.Column("last_name", sa.String(255), nullable=True),
        sa.Column("middle_name", VARCHAR100, nullable=True),
        sa.Column("preferred_name", VARCHAR100, nullable=True),
        sa.Column(
            "gender",
            sa.Enum("M", "F", "O", "U", name="genderenum"),
            nullable=True,
        ),
        sa.Column(
            "title",
            sa.Enum("Mr", "Mrs", "Ms", "Dr", "Other", name="titleenum"),
            nullable=True,
        ),
        sa.Column("mobile", VARCHAR20, nullable=True),
        sa.Column("alt_phone", VARCHAR20, nullable=True),
        sa.Column("email", VARCHAR255, nullable=True),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "INACTIVE", "DECEASED", "MOVED", name="memberstatus"),
            nullable=False,
            server_default="ACTIVE",
        ),
        sa.Column(
            "contact_preference",
            sa.Enum("YES", "NO", "UNSPECIFIED", name="contactpreference"),
            nullable=False,
            server_default="UNSPECIFIED",
        ),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_member_centre_id", "member", ["centre_id"])

    # ------------------------------------------------------------------
    # member_address
    # ------------------------------------------------------------------
    op.create_table(
        "member_address",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("member_id", CHAR36, sa.ForeignKey("member.id"), nullable=False),
        sa.Column(
            "address_type",
            sa.Enum("HOME", "POSTAL", "OTHER", name="addresstype"),
            nullable=False,
            server_default="HOME",
        ),
        sa.Column("street_address", VARCHAR255, nullable=True),
        sa.Column("suburb", VARCHAR100, nullable=True),
        sa.Column(
            "state",
            sa.Enum("NSW", "VIC", "WA", "SA", "QLD", "ACT", "TAS", "NT", name="australianstate"),
            nullable=True,
        ),
        sa.Column("postcode", CHAR4, nullable=True),
        sa.Column("country", VARCHAR100, nullable=False, server_default="Australia"),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_member_address_member_id", "member_address", ["member_id"])

    # ------------------------------------------------------------------
    # sevadar
    # ------------------------------------------------------------------
    op.create_table(
        "sevadar",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("member_id", CHAR36, sa.ForeignKey("member.id"), nullable=False),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "INACTIVE", "BLOCKED", "PENDING", name="sevdarstatus"),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("birth_year", sa.SmallInteger(), nullable=True),
        sa.Column("year_initiated", sa.SmallInteger(), nullable=True),
        sa.Column("is_initiated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("current_occupation", VARCHAR100, nullable=True),
        sa.Column("previous_occupation", VARCHAR100, nullable=True),
        sa.Column("relevant_experience_yrs", sa.Numeric(4, 1), nullable=True),
        sa.Column("induction_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("qr_code", VARCHAR64, nullable=True),
        sa.Column("general_comments", sa.Text(), nullable=True),
        sa.Column("seva_continuous_start_date", sa.Date(), nullable=True),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_verified_at", sa.Date(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("member_id", name="uq_sevadar_member_id"),
        sa.UniqueConstraint("qr_code", name="uq_sevadar_qr_code"),
    )
    op.create_index("ix_sevadar_member_id", "sevadar", ["member_id"])

    # ------------------------------------------------------------------
    # event_type
    # ------------------------------------------------------------------
    op.create_table(
        "event_type",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("code", VARCHAR20, nullable=False),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_event_type_code"),
    )
    op.create_index("ix_event_type_code", "event_type", ["code"])

    # ------------------------------------------------------------------
    # seva_area
    # ------------------------------------------------------------------
    op.create_table(
        "seva_area",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("parent_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=True),
        sa.Column("event_type_id", CHAR36, sa.ForeignKey("event_type.id"), nullable=False),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("code", VARCHAR30, nullable=False),
        sa.Column("depth", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_seva_area_code"),
    )
    op.create_index("ix_seva_area_code", "seva_area", ["code"])
    op.create_index("ix_seva_area_parent_id", "seva_area", ["parent_id"])
    op.create_index("ix_seva_area_event_type_id", "seva_area", ["event_type_id"])

    # ------------------------------------------------------------------
    # event
    # ------------------------------------------------------------------
    op.create_table(
        "event",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("event_type_id", CHAR36, sa.ForeignKey("event_type.id"), nullable=False),
        sa.Column("name", VARCHAR200, nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_event_centre_id", "event", ["centre_id"])
    op.create_index("ix_event_event_type_id", "event", ["event_type_id"])

    # ------------------------------------------------------------------
    # seva
    # ------------------------------------------------------------------
    op.create_table(
        "seva",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("sevadar_id", CHAR36, sa.ForeignKey("sevadar.id"), nullable=False),
        sa.Column("event_id", CHAR36, sa.ForeignKey("event.id"), nullable=False),
        sa.Column("seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "SEVADAR",
                "COORDINATOR",
                "ASSISTANT_COORDINATOR",
                "LEAD",
                name="sevarole",
            ),
            nullable=False,
            server_default="SEVADAR",
        ),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "INACTIVE", "CLOSED", name="sevastatus"),
            nullable=False,
            server_default="ACTIVE",
        ),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_seva_sevadar_id", "seva", ["sevadar_id"])
    op.create_index("ix_seva_event_id", "seva", ["event_id"])
    op.create_index("ix_seva_seva_area_id", "seva", ["seva_area_id"])

    # ------------------------------------------------------------------
    # waitlist_type
    # ------------------------------------------------------------------
    op.create_table(
        "waitlist_type",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("code", VARCHAR30, nullable=False),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_waitlist_type_code"),
    )
    op.create_index("ix_waitlist_type_code", "waitlist_type", ["code"])

    # ------------------------------------------------------------------
    # waitlist_entry
    # ------------------------------------------------------------------
    op.create_table(
        "waitlist_entry",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("member_id", CHAR36, sa.ForeignKey("member.id"), nullable=False),
        sa.Column(
            "waitlist_type_id", CHAR36, sa.ForeignKey("waitlist_type.id"), nullable=False
        ),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "status",
            sa.Enum(
                "WAITING", "CONTACTED", "ACCEPTED", "DECLINED", "REMOVED",
                name="waitliststatus",
            ),
            nullable=False,
            server_default="WAITING",
        ),
        sa.Column("assigned_caller_id", CHAR36, sa.ForeignKey("user.id"), nullable=True),
        sa.Column("can_reach_on_time", sa.Boolean(), nullable=True),
        sa.Column("wednesday_available", sa.Boolean(), nullable=True),
        sa.Column(
            "transport_mode",
            sa.Enum(
                "OWN_CAR", "PUBLIC", "CARPOOL", "BUS", "OTHER", name="transportmode"
            ),
            nullable=True,
        ),
        sa.Column("has_family_dependent", sa.Boolean(), nullable=True),
        sa.Column("family_arrangement", sa.Text(), nullable=True),
        sa.Column("original_waitlisted_at", sa.Date(), nullable=False),
        sa.Column("revised_waitlisted_at", sa.Date(), nullable=True),
        sa.Column("revised_by_user_id", CHAR36, sa.ForeignKey("user.id"), nullable=True),
        sa.Column("is_available", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "member_id", "waitlist_type_id", "centre_id", name="uq_waitlist_entry"
        ),
    )
    op.create_index("ix_waitlist_entry_member_id", "waitlist_entry", ["member_id"])
    op.create_index(
        "ix_waitlist_entry_waitlist_type_id", "waitlist_entry", ["waitlist_type_id"]
    )
    op.create_index("ix_waitlist_entry_centre_id", "waitlist_entry", ["centre_id"])

    # ------------------------------------------------------------------
    # waitlist_seva_restriction
    # ------------------------------------------------------------------
    op.create_table(
        "waitlist_seva_restriction",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "waitlist_entry_id", CHAR36, sa.ForeignKey("waitlist_entry.id"), nullable=False
        ),
        sa.Column("seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_waitlist_seva_restriction_entry_id",
        "waitlist_seva_restriction",
        ["waitlist_entry_id"],
    )

    # ------------------------------------------------------------------
    # waitlist_contact_attempt
    # ------------------------------------------------------------------
    op.create_table(
        "waitlist_contact_attempt",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "waitlist_entry_id", CHAR36, sa.ForeignKey("waitlist_entry.id"), nullable=False
        ),
        sa.Column("attempted_at", sa.DateTime(), nullable=False),
        sa.Column("attempted_by", CHAR36, sa.ForeignKey("user.id"), nullable=False),
        sa.Column(
            "outcome",
            sa.Enum(
                "NO_ANSWER", "LEFT_MESSAGE", "SPOKE", "DECLINED", "ACCEPTED",
                name="contactoutcome",
            ),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_waitlist_contact_attempt_entry_id",
        "waitlist_contact_attempt",
        ["waitlist_entry_id"],
    )

    # ------------------------------------------------------------------
    # rotation_cycle
    # ------------------------------------------------------------------
    op.create_table(
        "rotation_cycle",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column("centre_id", CHAR36, sa.ForeignKey("centre.id"), nullable=False),
        sa.Column("category_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column("name", VARCHAR100, nullable=False),
        sa.Column("cycle_year", sa.SmallInteger(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("DRAFT", "IN_REVIEW", "CONFIRMED", "COMPLETE", name="cyclestatus"),
            nullable=False,
            server_default="DRAFT",
        ),
        sa.Column("opens_at", sa.Date(), nullable=True),
        sa.Column("target_close_at", sa.Date(), nullable=True),
        sa.Column("confirmed_at", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "centre_id", "category_area_id", "cycle_year", name="uq_rotation_cycle"
        ),
    )
    op.create_index("ix_rotation_cycle_centre_id", "rotation_cycle", ["centre_id"])
    op.create_index(
        "ix_rotation_cycle_category_area_id", "rotation_cycle", ["category_area_id"]
    )

    # ------------------------------------------------------------------
    # rotation_proposal
    # ------------------------------------------------------------------
    op.create_table(
        "rotation_proposal",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "rotation_cycle_id", CHAR36, sa.ForeignKey("rotation_cycle.id"), nullable=False
        ),
        sa.Column("member_id", CHAR36, sa.ForeignKey("member.id"), nullable=False),
        sa.Column("current_seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=True),
        sa.Column("current_seva_start_date", sa.Date(), nullable=True),
        sa.Column(
            "proposed_seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=True
        ),
        sa.Column(
            "action",
            sa.Enum(
                "KEEP", "ROTATE", "DISCONTINUE", "NEW", "REMOVE_FROM_WAITLIST",
                name="proposalaction",
            ),
            nullable=False,
            server_default="KEEP",
        ),
        sa.Column("from_waitlist", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "waitlist_entry_id", CHAR36, sa.ForeignKey("waitlist_entry.id"), nullable=True
        ),
        sa.Column("discontinuation_reason", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("DRAFT", "CONFIRMED", name="proposalstatus"),
            nullable=False,
            server_default="DRAFT",
        ),
        sa.Column("confirmed_by", CHAR36, sa.ForeignKey("user.id"), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("rotation_cycle_id", "member_id", name="uq_rotation_proposal"),
    )
    op.create_index(
        "ix_rotation_proposal_cycle_id", "rotation_proposal", ["rotation_cycle_id"]
    )
    op.create_index("ix_rotation_proposal_member_id", "rotation_proposal", ["member_id"])

    # ------------------------------------------------------------------
    # rotation_lead_feedback
    # ------------------------------------------------------------------
    op.create_table(
        "rotation_lead_feedback",
        sa.Column("id", CHAR36, primary_key=True),
        sa.Column(
            "rotation_proposal_id",
            CHAR36,
            sa.ForeignKey("rotation_proposal.id"),
            nullable=False,
        ),
        sa.Column("member_id", CHAR36, sa.ForeignKey("member.id"), nullable=False),
        sa.Column("lead_id", CHAR36, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("seva_area_id", CHAR36, sa.ForeignKey("seva_area.id"), nullable=False),
        sa.Column("rating_attendance", sa.SmallInteger(), nullable=True),
        sa.Column("rating_punctuality", sa.SmallInteger(), nullable=True),
        sa.Column("rating_follows_instructions", sa.SmallInteger(), nullable=True),
        sa.Column("rating_responsible", sa.SmallInteger(), nullable=True),
        sa.Column("rating_team_player", sa.SmallInteger(), nullable=True),
        sa.Column("rating_takes_initiative", sa.SmallInteger(), nullable=True),
        sa.Column("wants_to_continue", sa.Boolean(), nullable=True),
        sa.Column("can_attend_wednesday", sa.Boolean(), nullable=True),
        sa.Column(
            "recommends_action",
            sa.Enum("KEEP", "ROTATE", "DISCONTINUE", name="recommendedaction"),
            nullable=True,
        ),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", CHAR36, nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", CHAR36, nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "rotation_proposal_id", "lead_id", name="uq_rotation_lead_feedback"
        ),
    )
    op.create_index(
        "ix_rotation_lead_feedback_proposal_id",
        "rotation_lead_feedback",
        ["rotation_proposal_id"],
    )
    op.create_index(
        "ix_rotation_lead_feedback_member_id", "rotation_lead_feedback", ["member_id"]
    )
    op.create_index(
        "ix_rotation_lead_feedback_seva_area_id", "rotation_lead_feedback", ["seva_area_id"]
    )


def downgrade() -> None:
    op.drop_table("rotation_lead_feedback")
    op.drop_table("rotation_proposal")
    op.drop_table("rotation_cycle")
    op.drop_table("waitlist_contact_attempt")
    op.drop_table("waitlist_seva_restriction")
    op.drop_table("waitlist_entry")
    op.drop_table("waitlist_type")
    op.drop_table("seva")
    op.drop_table("event")
    op.drop_table("seva_area")
    op.drop_table("event_type")
    op.drop_table("sevadar")
    op.drop_table("member_address")
    op.drop_table("member")
    op.drop_table("user_centre_role")
    op.drop_table("role_permission")
    op.drop_table("permission")
    op.drop_table("role")
    op.drop_table("user")
    op.drop_table("centre")
