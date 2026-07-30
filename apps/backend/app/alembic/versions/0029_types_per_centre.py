"""Scope document_type / certificate_type catalogs per centre.

Previously a single shared catalog (like Skill/Language); each centre now
manages its own list, matching how every other admin surface (sevadars,
waitlist, rotation) is centre-scoped. Existing global rows are duplicated
once per centre (same name/flags, new id), and existing sevadar_certificate
rows are re-pointed to the duplicate matching their own sevadar's centre
(verified beforehand: all 2204 rows resolve a centre via sevadar->member).
sevadar_document has no rows yet, so no repointing is needed there.

Downgrade only reverses the schema (drops centre_id + constraints) — it
does not attempt to collapse the per-centre duplicates back into one shared
row, since flags may have diverged per centre by then.

Revision ID: 0029_types_per_centre
Revises: 0028_certificate_type_perm
Create Date: 2026-07-13
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0029_types_per_centre"
down_revision = "0028_certificate_type_perm"
branch_labels = None
depends_on = None

C36 = sa.String(36)


def _new_uuid() -> str:
    return str(uuid.uuid7())


def _utc_now_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    now = _utc_now_naive()
    centre_ids = [r[0] for r in bind.execute(sa.text("SELECT id FROM centre")).all()]

    # --- certificate_type ---------------------------------------------------
    op.add_column("certificate_type", sa.Column("centre_id", C36, nullable=True))
    # Drop the old name-only unique constraint up front — otherwise inserting
    # the per-centre duplicates (same name, different centre_id) collides
    # with the still-present original row.
    if is_sqlite:
        op.drop_index("uq_certificate_type_name", table_name="certificate_type")
    else:
        op.drop_constraint("uq_certificate_type_name", "certificate_type", type_="unique")

    cert_rows = bind.execute(
        sa.text(
            "SELECT id, name, requires_id_number, requires_expiry, show_on_report, "
            "is_active FROM certificate_type"
        )
    ).all()
    cert_map: dict[str, dict[str, str]] = {}  # old_id -> {centre_id: new_id}
    if cert_rows and not centre_ids:
        raise RuntimeError("Cannot scope certificate types without at least one centre")
    for row in cert_rows:
        cert_map[row.id] = {}
        for cid in centre_ids:
            new_id = _new_uuid()
            cert_map[row.id][cid] = new_id
            bind.execute(
                sa.text(
                    "INSERT INTO certificate_type (id, name, requires_id_number, "
                    "requires_expiry, show_on_report, is_active, centre_id, "
                    "created_at, updated_at) VALUES (:id, :name, :rid, :rex, :sor, "
                    ":active, :cid, :now, :now)"
                ),
                {
                    "id": new_id,
                    "name": row.name,
                    "rid": row.requires_id_number,
                    "rex": row.requires_expiry,
                    "sor": row.show_on_report,
                    "active": row.is_active,
                    "cid": cid,
                    "now": now,
                },
            )

    sc_rows = bind.execute(
        sa.text(
            "SELECT sc.id, sc.certificate_type_id, m.centre_id "
            "FROM sevadar_certificate sc "
            "JOIN sevadar s ON s.id = sc.sevadar_id "
            "JOIN member m ON m.id = s.member_id"
        )
    ).all()
    for row in sc_rows:
        mapping = cert_map.get(row.certificate_type_id)
        new_id = mapping.get(row.centre_id) if mapping else None
        if new_id is None:
            continue
        bind.execute(
            sa.text("UPDATE sevadar_certificate SET certificate_type_id = :nid WHERE id = :id"),
            {"nid": new_id, "id": row.id},
        )

    old_cert_ids = list(cert_map.keys())
    if old_cert_ids:
        bind.execute(
            sa.text("DELETE FROM certificate_type WHERE id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": old_cert_ids},
        )

    if is_sqlite:
        with op.batch_alter_table("certificate_type", recreate="always") as batch_op:
            batch_op.alter_column("centre_id", existing_type=C36, nullable=False)
            batch_op.create_foreign_key(
                "fk_certificate_type_centre", "centre", ["centre_id"], ["id"]
            )
        op.create_index("ix_certificate_type_centre_id", "certificate_type", ["centre_id"])
        op.create_index(
            "uq_certificate_type_centre_name",
            "certificate_type",
            ["centre_id", "name"],
            unique=True,
        )
    else:
        op.create_index("ix_certificate_type_centre_id", "certificate_type", ["centre_id"])
        op.alter_column("certificate_type", "centre_id", existing_type=C36, nullable=False)
        op.create_foreign_key(
            "fk_certificate_type_centre", "certificate_type", "centre", ["centre_id"], ["id"]
        )
        op.create_unique_constraint(
            "uq_certificate_type_centre_name", "certificate_type", ["centre_id", "name"]
        )

    # --- sevadar_document_type -----------------------------------------------
    if is_sqlite:
        with op.batch_alter_table("sevadar_document_type", recreate="always") as batch_op:
            batch_op.add_column(sa.Column("centre_id", C36, nullable=True))
            batch_op.drop_constraint("uq_sevadar_document_type_name", type_="unique")
    else:
        op.add_column("sevadar_document_type", sa.Column("centre_id", C36, nullable=True))
        op.drop_constraint("uq_sevadar_document_type_name", "sevadar_document_type", type_="unique")

    doc_rows = bind.execute(
        sa.text("SELECT id, name, is_required, is_active FROM sevadar_document_type")
    ).all()
    old_doc_ids = []
    if doc_rows and not centre_ids:
        raise RuntimeError("Cannot scope document types without at least one centre")
    for row in doc_rows:
        old_doc_ids.append(row.id)
        for cid in centre_ids:
            new_id = _new_uuid()
            bind.execute(
                sa.text(
                    "INSERT INTO sevadar_document_type (id, name, is_required, "
                    "is_active, centre_id, created_at, updated_at) VALUES "
                    "(:id, :name, :req, :active, :cid, :now, :now)"
                ),
                {
                    "id": new_id,
                    "name": row.name,
                    "req": row.is_required,
                    "active": row.is_active,
                    "cid": cid,
                    "now": now,
                },
            )

    # sevadar_document has no rows yet (feature just shipped) — no repoint needed.
    if old_doc_ids:
        bind.execute(
            sa.text("DELETE FROM sevadar_document_type WHERE id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": old_doc_ids},
        )

    if is_sqlite:
        with op.batch_alter_table("sevadar_document_type", recreate="always") as batch_op:
            batch_op.alter_column("centre_id", existing_type=C36, nullable=False)
            batch_op.create_foreign_key(
                "fk_sevadar_document_type_centre", "centre", ["centre_id"], ["id"]
            )
        op.create_index(
            "ix_sevadar_document_type_centre_id", "sevadar_document_type", ["centre_id"]
        )
        op.create_index(
            "uq_sevadar_document_type_centre_name",
            "sevadar_document_type",
            ["centre_id", "name"],
            unique=True,
        )
    else:
        op.create_index(
            "ix_sevadar_document_type_centre_id", "sevadar_document_type", ["centre_id"]
        )
        op.alter_column("sevadar_document_type", "centre_id", existing_type=C36, nullable=False)
        op.create_foreign_key(
            "fk_sevadar_document_type_centre",
            "sevadar_document_type",
            "centre",
            ["centre_id"],
            ["id"],
        )
        op.create_unique_constraint(
            "uq_sevadar_document_type_centre_name",
            "sevadar_document_type",
            ["centre_id", "name"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if is_sqlite:
        op.drop_index("uq_sevadar_document_type_centre_name", table_name="sevadar_document_type")
        op.drop_index("ix_sevadar_document_type_centre_id", table_name="sevadar_document_type")
        with op.batch_alter_table("sevadar_document_type", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_sevadar_document_type_centre", type_="foreignkey")
            batch_op.drop_column("centre_id")
    else:
        op.drop_constraint(
            "uq_sevadar_document_type_centre_name", "sevadar_document_type", type_="unique"
        )
        op.drop_constraint(
            "fk_sevadar_document_type_centre", "sevadar_document_type", type_="foreignkey"
        )
        op.drop_index("ix_sevadar_document_type_centre_id", table_name="sevadar_document_type")
        op.drop_column("sevadar_document_type", "centre_id")
    if is_sqlite:
        op.create_index(
            "uq_sevadar_document_type_name",
            "sevadar_document_type",
            ["name"],
            unique=True,
        )
    else:
        op.create_unique_constraint(
            "uq_sevadar_document_type_name", "sevadar_document_type", ["name"]
        )

    if is_sqlite:
        op.drop_index("uq_certificate_type_centre_name", table_name="certificate_type")
        op.drop_index("ix_certificate_type_centre_id", table_name="certificate_type")
        with op.batch_alter_table("certificate_type", recreate="always") as batch_op:
            batch_op.drop_constraint("fk_certificate_type_centre", type_="foreignkey")
            batch_op.drop_column("centre_id")
    else:
        op.drop_constraint("uq_certificate_type_centre_name", "certificate_type", type_="unique")
        op.drop_constraint("fk_certificate_type_centre", "certificate_type", type_="foreignkey")
        op.drop_index("ix_certificate_type_centre_id", table_name="certificate_type")
        op.drop_column("certificate_type", "centre_id")
    if is_sqlite:
        op.create_index(
            "uq_certificate_type_name",
            "certificate_type",
            ["name"],
            unique=True,
        )
    else:
        op.create_unique_constraint("uq_certificate_type_name", "certificate_type", ["name"])
