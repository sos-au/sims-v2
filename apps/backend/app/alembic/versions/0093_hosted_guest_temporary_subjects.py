"""Hosted guest profiles and temporary attendance subjects.

Revision ID: 0093_hosted_guest_temporary_subjects
Revises: 0092_sevadar_operational_placement
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0093_hosted_guest_temporary_subjects"
down_revision = "0092_sevadar_operational_placement"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sevadar",
        sa.Column(
            "profile_kind",
            sa.String(length=16),
            nullable=False,
            server_default="PERMANENT",
        ),
    )

    op.create_table(
        "hosted_guest_profile",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("local_sevadar_id", sa.String(length=36), nullable=False),
        sa.Column("ops_centre_id", sa.String(length=36), nullable=False),
        sa.Column("home_sevadar_id", sa.String(length=36), nullable=False),
        sa.Column("home_centre_id", sa.String(length=36), nullable=False),
        sa.Column("home_centre_code", sa.String(length=10), nullable=False),
        sa.Column("home_centre_name", sa.String(length=255), nullable=False),
        sa.Column("handoff_id", sa.String(length=36), nullable=False),
        sa.Column("home_placement_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("valid_from", sa.DateTime(), nullable=False),
        sa.Column("valid_to", sa.DateTime(), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["local_sevadar_id"], ["sevadar.id"]),
        sa.ForeignKeyConstraint(["ops_centre_id"], ["centre.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("handoff_id", name="uq_hosted_guest_handoff_id"),
    )
    op.create_index(
        "ix_hosted_guest_home",
        "hosted_guest_profile",
        ["home_sevadar_id", "home_centre_code"],
    )
    op.create_index(
        "ix_hosted_guest_profile_local_sevadar_id",
        "hosted_guest_profile",
        ["local_sevadar_id"],
    )
    op.create_index(
        "ix_hosted_guest_profile_ops_centre_id",
        "hosted_guest_profile",
        ["ops_centre_id"],
    )

    op.create_table(
        "temporary_attendance_subject",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=True),
        sa.Column("last_name", sa.String(length=255), nullable=True),
        sa.Column("mobile", sa.String(length=20), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("linked_sevadar_id", sa.String(length=36), nullable=True),
        sa.Column("collected_at", sa.DateTime(), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["linked_sevadar_id"], ["sevadar.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_temp_subject_centre_status",
        "temporary_attendance_subject",
        ["centre_id", "status"],
    )

    op.create_table(
        "temporary_card_assignment",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("temporary_subject_id", sa.String(length=36), nullable=False),
        sa.Column("display_code", sa.String(length=32), nullable=False),
        sa.Column("bearer_digest", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("assigned_from", sa.DateTime(), nullable=False),
        sa.Column("assigned_to", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["temporary_subject_id"], ["temporary_attendance_subject.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_temp_card_centre_code",
        "temporary_card_assignment",
        ["centre_id", "display_code"],
    )
    op.create_index(
        "ix_temporary_card_assignment_bearer_digest",
        "temporary_card_assignment",
        ["bearer_digest"],
    )

    op.create_table(
        "temporary_subject_attendance",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("temporary_subject_id", sa.String(length=36), nullable=False),
        sa.Column("centre_id", sa.String(length=36), nullable=False),
        sa.Column("seva_area_id", sa.String(length=36), nullable=True),
        sa.Column("start_time", sa.DateTime(), nullable=True),
        sa.Column("end_time", sa.DateTime(), nullable=True),
        sa.Column("business_day", sa.Date(), nullable=True),
        sa.Column("event_time", sa.DateTime(), nullable=True),
        sa.Column("event_end_time", sa.DateTime(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("capture_method", sa.String(length=16), nullable=False),
        sa.Column("provenance_confidence", sa.String(length=9), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("card_reference", sa.String(length=128), nullable=True),
        sa.Column("manual_reason", sa.String(length=500), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["centre_id"], ["centre.id"]),
        sa.ForeignKeyConstraint(["seva_area_id"], ["seva_area.id"]),
        sa.ForeignKeyConstraint(["temporary_subject_id"], ["temporary_attendance_subject.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_temp_attendance_business_day",
        "temporary_subject_attendance",
        ["business_day"],
    )
    op.create_index(
        "ix_temporary_subject_attendance_recorded_at",
        "temporary_subject_attendance",
        ["recorded_at"],
    )


def downgrade() -> None:
    op.drop_table("temporary_subject_attendance")
    op.drop_table("temporary_card_assignment")
    op.drop_table("temporary_attendance_subject")
    op.drop_table("hosted_guest_profile")
    op.drop_column("sevadar", "profile_kind")
