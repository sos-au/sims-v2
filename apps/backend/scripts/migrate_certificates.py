"""Migrate legacy certificates into the certificate tables.

Legacy skills are intentionally excluded. Skills are retired and must not be
written to the v2 database.
"""

import os
import sqlite3
from datetime import date

from sqlalchemy import text

from app.core.database import create_configured_engine
from app.models.base import new_uuid

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

legacy_certs = lite.execute(
    "SELECT id, name, requires_id, requires_exp_dt, add_to_seva_report FROM sevamgmt_certificate"
).fetchall()

cert_type_uuid_by_legacy_id: dict[tuple[int, str], str] = {}
with engine.begin() as conn:
    centre_ids = [row[0] for row in conn.execute(text("SELECT id FROM centre"))]
    for centre_id in centre_ids:
        for row in legacy_certs:
            new_id = new_uuid()
            conn.execute(
                text(
                    "INSERT INTO certificate_type "
                    "(id, centre_id, name, requires_id_number, requires_expiry, "
                    "show_on_report, created_at, updated_at) "
                    "VALUES (:id, :centre_id, :name, :req_id, :req_exp, :report, "
                    "NOW(), NOW())"
                ),
                {
                    "id": new_id,
                    "centre_id": centre_id,
                    "name": row["name"],
                    "req_id": bool(row["requires_id"]),
                    "req_exp": bool(row["requires_exp_dt"]),
                    "report": bool(row["add_to_seva_report"]),
                },
            )
            cert_type_uuid_by_legacy_id[(row["id"], centre_id)] = new_id

print(f"certificate types inserted: {len(cert_type_uuid_by_legacy_id)}")

sevadar_by_key: dict[tuple[str | None, str | None], tuple[str, str]] = {}
with engine.connect() as conn:
    for row in conn.execute(
        text(
            "SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob, m.centre_id AS centre_id "
            "FROM sevadar sv JOIN sangat m ON m.id = sv.sangat_id"
        )
    ):
        sevadar_by_key[(row.fn, row.mob)] = (row.sid, row.centre_id)

cert_rows = lite.execute(
    """
    SELECT p.first_name AS first_name, p.mobile AS mobile,
           sc.cert_name_id AS cert_type_legacy_id,
           sc.cert_id AS cert_id_str,
           sc.expiry_date AS expiry_date
    FROM sevamgmt_sevadar_certificate sc
    JOIN sevamgmt_sevadar sv ON sv.id = sc.sevadar_id
    JOIN sangat_person p ON p.id = sv.person_id
    """
).fetchall()

certs_inserted = 0
certs_unmatched = 0
with engine.begin() as conn:
    for row in cert_rows:
        sevadar = sevadar_by_key.get((row["first_name"], row["mobile"]))
        if not sevadar:
            certs_unmatched += 1
            continue
        sevadar_id, centre_id = sevadar
        certificate_type_id = cert_type_uuid_by_legacy_id.get(
            (row["cert_type_legacy_id"], centre_id)
        )
        if not certificate_type_id:
            continue

        id_number = row["cert_id_str"]
        if id_number is not None:
            id_number = id_number.strip() or None
        expiry_date = None
        if row["expiry_date"]:
            try:
                expiry_date = date.fromisoformat(str(row["expiry_date"])[:10])
            except ValueError:
                expiry_date = None

        conn.execute(
            text(
                "INSERT INTO sevadar_certificate "
                "(id, sevadar_id, certificate_type_id, id_number, expiry_date, file_id, "
                "created_at, updated_at) "
                "VALUES (:id, :sid, :ctid, :id_num, :exp_dt, NULL, NOW(), NOW())"
            ),
            {
                "id": new_uuid(),
                "sid": sevadar_id,
                "ctid": certificate_type_id,
                "id_num": id_number,
                "exp_dt": expiry_date,
            },
        )
        certs_inserted += 1

lite.close()
print(f"legacy sevadar_cert rows: {len(cert_rows)}")
print(f"sevadar_certs inserted:   {certs_inserted}")
print(f"sevadar_certs unmatched:   {certs_unmatched}")
