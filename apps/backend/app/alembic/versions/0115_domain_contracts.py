"""Establish the approved v2 domain values and field ownership."""

from __future__ import annotations

from importlib import import_module

import sqlalchemy as sa
from alembic import op

revision = "0115_domain_contracts"
down_revision = "0114_merge_certificate_and_role_heads"
branch_labels = None
depends_on = None


SANGAT_GENDER = sa.Enum("MALE", "FEMALE", name="genderenum", create_constraint=True)
SANGAT_TITLE = sa.Enum("MR", "MRS", "MS", "OTHER", name="titleenum", create_constraint=True)
SANGAT_STATUS = sa.Enum(
    "ACTIVE",
    "INACTIVE",
    "LEFT_COUNTRY",
    "OPTOUT",
    "MOVED_INTERSTATE",
    "UNREACHABLE_BY_PHONE",
    name="sangatstatus",
    create_constraint=True,
)
SEVADAR_STATUS = sa.Enum(
    "Active",
    "Cancelled",
    "On Break",
    "Pipeline",
    "Closed",
    "Blocked",
    name="sevadarstatus",
    create_constraint=True,
)
SEVA_ROLE = sa.Enum(
    "SEVADAR",
    "HEAD_SEVADAR",
    "SECOND_INCHARGE",
    "RELIEF_SEVADAR",
    "ASSISTANT_SECRETARY",
    "TREASURER",
    "CONVENOR",
    "SECRETARY",
    "NATIONAL_TREASURER",
    "CHAIRMAN",
    "REPRESENTATIVE",
    "THIRD_INCHARGE",
    name="sevarole",
    create_constraint=True,
)


def _normalise_legacy_sangat_values(bind) -> None:
    bind.execute(
        sa.text(
            "UPDATE sangat SET "
            "gender = CASE gender "
            "WHEN 'M' THEN 'MALE' WHEN 'F' THEN 'FEMALE' "
            "WHEN 'O' THEN NULL WHEN 'U' THEN NULL ELSE gender END, "
            "title = CASE title "
            "WHEN 'Mr' THEN 'MR' WHEN 'Mrs' THEN 'MRS' WHEN 'Ms' THEN 'MS' "
            "WHEN 'Dr' THEN 'OTHER' WHEN 'Other' THEN 'OTHER' ELSE title END, "
            "status = CASE status "
            "WHEN 'DECEASED' THEN 'INACTIVE' "
            "WHEN 'MOVED' THEN 'MOVED_INTERSTATE' ELSE status END"
        )
    )


def _recover_stale_sangat_temp_table(bind) -> None:
    temp_table = "_alembic_tmp_sangat"
    exists = bind.execute(
        sa.text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :table_name"),
        {"table_name": temp_table},
    ).scalar()
    if exists is None:
        return

    # Start a SQLite write transaction before checking or dropping the table.
    bind.execute(sa.text(f'UPDATE "{temp_table}" SET id = id WHERE 1 = 0'))
    row_count = bind.execute(sa.text(f'SELECT COUNT(*) FROM "{temp_table}"')).scalar_one()
    if row_count:
        raise RuntimeError(
            f"Cannot resume 0115 domain contracts: {temp_table} contains {row_count} row(s)"
        )
    bind.exec_driver_sql(f'DROP TABLE "{temp_table}"')


def upgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    for trigger_name in ("trg_audit_log_updated_at", "trg_audit_log_updated_at_not_null"):
        bind.execute(sa.text(f'DROP TRIGGER IF EXISTS "{trigger_name}"'))
    trigger_module = None
    foreign_keys_enabled = True
    check_constraints_enabled = True
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0052_seva_assignment_integrity")
        trigger_module._drop_triggers(bind)
        foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
        check_constraints_enabled = bool(
            bind.exec_driver_sql("PRAGMA ignore_check_constraints").scalar()
        )
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
        bind.exec_driver_sql("PRAGMA ignore_check_constraints = ON")
    try:
        if sqlite:
            _recover_stale_sangat_temp_table(bind)
        else:
            op.alter_column(
                "sangat",
                "gender",
                existing_type=sa.Enum("M", "F", "O", "U", name="genderenum"),
                type_=sa.String(length=32),
            )
            op.alter_column(
                "sangat",
                "title",
                existing_type=sa.Enum("Mr", "Mrs", "Ms", "Dr", "Other", name="titleenum"),
                type_=sa.String(length=32),
            )
            op.alter_column(
                "sangat",
                "status",
                existing_type=sa.Enum(
                    "ACTIVE", "INACTIVE", "DECEASED", "MOVED", name="memberstatus"
                ),
                type_=sa.String(length=32),
            )
        _normalise_legacy_sangat_values(bind)
        with op.batch_alter_table("sangat", recreate="always") as batch:
            batch.alter_column("gender", existing_type=sa.String(length=32), type_=SANGAT_GENDER)
            batch.alter_column("title", existing_type=sa.String(length=32), type_=SANGAT_TITLE)
            batch.alter_column("status", existing_type=sa.String(length=32), type_=SANGAT_STATUS)
            batch.drop_column("email")
            batch.drop_column("birth_year")
            batch.drop_column("current_occupation")

        bind.execute(
            sa.text(
                "UPDATE sevadar SET status = CASE status "
                "WHEN 'ACTIVE' THEN 'Active' "
                "WHEN 'INACTIVE' THEN 'Closed' "
                "WHEN 'BLOCKED' THEN 'Blocked' "
                "WHEN 'PENDING' THEN 'Pipeline' "
                "ELSE status END"
            )
        )
        with op.batch_alter_table("sevadar", recreate="always") as batch:
            batch.add_column(sa.Column("email", sa.String(length=255), nullable=True))
            batch.alter_column(
                "status",
                existing_type=sa.String(),
                type_=SEVADAR_STATUS,
                server_default="Pipeline",
            )
            batch.drop_column("verified")
            batch.drop_column("last_verified_at")

        with op.batch_alter_table("seva", recreate="always") as batch:
            batch.alter_column("role", existing_type=sa.String(), type_=SEVA_ROLE)

        op.execute(
            sa.text(
                "DELETE FROM legacy_configuration_code WHERE field_name IN "
                "('Master Tour Only', 'External Contractor', 'Skill Type', 'Verification Status')"
            )
        )
    finally:
        if sqlite:
            bind.exec_driver_sql(
                f"PRAGMA ignore_check_constraints = {1 if check_constraints_enabled else 0}"
            )
            bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
            trigger_module._create_sqlite_triggers()
            updated_at_module = import_module("app.alembic.versions.0049_updated_at_authority")
            updated_at_module._apply(strict=True)
            for trigger_name in (
                "trg_audit_log_updated_at",
                "trg_audit_log_updated_at_not_null",
            ):
                bind.execute(sa.text(f'DROP TRIGGER IF EXISTS "{trigger_name}"'))


def downgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"
    trigger_module = None
    foreign_keys_enabled = True
    if sqlite:
        trigger_module = import_module("app.alembic.versions.0052_seva_assignment_integrity")
        trigger_module._drop_triggers(bind)
        foreign_keys_enabled = bool(bind.exec_driver_sql("PRAGMA foreign_keys").scalar())
        bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
    old_gender = sa.Enum("M", "F", "O", "U", name="genderenum", create_constraint=True)
    old_title = sa.Enum("Mr", "Mrs", "Ms", "Dr", "Other", name="titleenum", create_constraint=True)
    old_status = sa.Enum("ACTIVE", "INACTIVE", "DECEASED", "MOVED", name="memberstatus")
    old_sevadar_status = sa.Enum(
        "ACTIVE", "INACTIVE", "BLOCKED", "PENDING", name="sevdarstatus", create_constraint=True
    )
    old_role = sa.Enum(
        "SEVADAR",
        "COORDINATOR",
        "ASSISTANT_COORDINATOR",
        "LEAD",
        name="sevarole",
        create_constraint=True,
    )

    with op.batch_alter_table("seva", recreate="always") as batch:
        batch.alter_column("role", existing_type=SEVA_ROLE, type_=old_role)

    with op.batch_alter_table("sevadar", recreate="always") as batch:
        batch.drop_column("email")
        batch.alter_column("status", existing_type=SEVADAR_STATUS, type_=old_sevadar_status)
        batch.add_column(
            sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("last_verified_at", sa.Date(), nullable=True))

    with op.batch_alter_table("sangat", recreate="always") as batch:
        batch.alter_column("gender", existing_type=SANGAT_GENDER, type_=old_gender)
        batch.alter_column("title", existing_type=SANGAT_TITLE, type_=old_title)
        batch.alter_column("status", existing_type=SANGAT_STATUS, type_=old_status)
        batch.add_column(sa.Column("email", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("birth_year", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("current_occupation", sa.String(length=100), nullable=True))
    if sqlite:
        bind.exec_driver_sql(f"PRAGMA foreign_keys = {1 if foreign_keys_enabled else 0}")
        assert trigger_module is not None
        trigger_module._create_sqlite_triggers()
        updated_at_module = import_module("app.alembic.versions.0049_updated_at_authority")
        updated_at_module._apply(strict=True)
