"""Migrate legacy skills and certificates into skill and certificate tables.

Legacy sevadar -> new sevadar matched via person (first_name, mobile) -> member -> sevadar,
exactly as in migrate_availability.py. Safe to re-run (wipes target tables first).

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/migrate_skills_certs.py
"""

import os
import sqlite3
import uuid
from datetime import date

from sqlalchemy import text

from app.core.database import create_configured_engine

lite = sqlite3.connect("/app/legacy_db.sqlite3")
lite.row_factory = sqlite3.Row
engine = create_configured_engine(os.environ["DB_URL"])

# ---------------------------------------------------------------------------
# Build type_id -> category name from configmgmt_codes (field_name='Skill Type')
# ---------------------------------------------------------------------------
type_map: dict[str, str] = {}
for r in lite.execute(
    "SELECT field_value, short_description FROM configmgmt_codes WHERE field_name='Skill Type'"
).fetchall():
    type_map[r["field_value"]] = r["short_description"]

# ---------------------------------------------------------------------------
# 1. Skill table — insert all legacy skills; keep legacy code -> new uuid
# ---------------------------------------------------------------------------
legacy_skills = lite.execute(
    "SELECT id, name, type_id FROM sevamgmt_skill"
).fetchall()

skill_uuid_by_code: dict[str, str] = {}  # legacy code -> new uuid

with engine.begin() as conn:
    conn.execute(text("DELETE FROM sevadar_skill"))
    conn.execute(text("DELETE FROM skill"))
    for r in legacy_skills:
        new_id = str(uuid.uuid4())
        category = type_map.get(r["type_id"]) if r["type_id"] else None
        conn.execute(
            text(
                "INSERT INTO skill (id, code, name, category, is_active, created_at, updated_at) "
                "VALUES (:id, :code, :name, :category, 1, NOW(), NOW())"
            ),
            {
                "id": new_id,
                "code": r["id"],
                "name": r["name"],
                "category": category,
            },
        )
        skill_uuid_by_code[r["id"]] = new_id

print(f"skills inserted:          {len(skill_uuid_by_code)}")

# ---------------------------------------------------------------------------
# 2. CertificateType table — insert all legacy certificate types
# ---------------------------------------------------------------------------
legacy_certs = lite.execute(
    "SELECT id, name, requires_id, requires_exp_dt, add_to_seva_report FROM sevamgmt_certificate"
).fetchall()

cert_type_uuid_by_legacy_id: dict[int, str] = {}  # legacy int id -> new uuid

with engine.begin() as conn:
    conn.execute(text("DELETE FROM sevadar_certificate"))
    conn.execute(text("DELETE FROM certificate_type"))
    for r in legacy_certs:
        new_id = str(uuid.uuid4())
        conn.execute(
            text(
                "INSERT INTO certificate_type "
                "(id, name, requires_id_number, requires_expiry, show_on_report, "
                "created_at, updated_at) "
                "VALUES (:id, :name, :req_id, :req_exp, :report, NOW(), NOW())"
            ),
            {
                "id": new_id,
                "name": r["name"],
                "req_id": bool(r["requires_id"]),
                "req_exp": bool(r["requires_exp_dt"]),
                "report": bool(r["add_to_seva_report"]),
            },
        )
        cert_type_uuid_by_legacy_id[r["id"]] = new_id

print(f"certificate types inserted: {len(cert_type_uuid_by_legacy_id)}")

# ---------------------------------------------------------------------------
# 3. Build (first_name, mobile) -> new sevadar id map from MySQL
# ---------------------------------------------------------------------------
sevadar_by_key: dict[tuple, str] = {}
with engine.connect() as conn:
    for r in conn.execute(
        text(
            "SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob "
            "FROM sevadar sv JOIN member m ON m.id = sv.member_id"
        )
    ):
        sevadar_by_key[(r.fn, r.mob)] = r.sid

# ---------------------------------------------------------------------------
# 4. SevadarSkill — migrate legacy sevadar_skills
# ---------------------------------------------------------------------------
skill_rows = lite.execute(
    """
    SELECT p.first_name AS first_name, p.mobile AS mobile, ss.skill_id AS skill_code
    FROM sevamgmt_sevadar_skills ss
    JOIN sevamgmt_sevadar sv ON sv.id = ss.sevadar_id
    JOIN sangat_person p ON p.id = sv.person_id
    """
).fetchall()

skills_inserted = 0
skills_unmatched = 0
seen_skills: set[tuple] = set()

with engine.begin() as conn:
    for r in skill_rows:
        sid = sevadar_by_key.get((r["first_name"], r["mobile"]))
        if not sid:
            skills_unmatched += 1
            continue
        skill_uuid = skill_uuid_by_code.get(r["skill_code"])
        if not skill_uuid:
            continue
        key = (sid, skill_uuid)
        if key in seen_skills:
            continue
        seen_skills.add(key)
        conn.execute(
            text(
                "INSERT INTO sevadar_skill "
                "(id, sevadar_id, skill_id, created_at, updated_at) "
                "VALUES (:id, :sid, :skid, NOW(), NOW())"
            ),
            {"id": str(uuid.uuid4()), "sid": sid, "skid": skill_uuid},
        )
        skills_inserted += 1

print(f"legacy sevadar_skill rows: {len(skill_rows)}")
print(f"sevadar_skills inserted:   {skills_inserted}")
print(f"sevadar_skills unmatched:  {skills_unmatched}")

# ---------------------------------------------------------------------------
# 5. SevadarCertificate — migrate legacy sevadar_certificate
# ---------------------------------------------------------------------------
cert_rows = lite.execute(
    """
    SELECT p.first_name AS first_name, p.mobile AS mobile,
           sc.cert_name_id AS cert_type_legacy_id,
           sc.cert_id AS cert_id_str,
           sc.expiry_date AS expiry_date,
           sc.document AS document
    FROM sevamgmt_sevadar_certificate sc
    JOIN sevamgmt_sevadar sv ON sv.id = sc.sevadar_id
    JOIN sangat_person p ON p.id = sv.person_id
    """
).fetchall()

certs_inserted = 0
certs_unmatched = 0

with engine.begin() as conn:
    for r in cert_rows:
        sid = sevadar_by_key.get((r["first_name"], r["mobile"]))
        if not sid:
            certs_unmatched += 1
            continue
        ct_uuid = cert_type_uuid_by_legacy_id.get(r["cert_type_legacy_id"])
        if not ct_uuid:
            continue

        # id_number: blank or None -> NULL
        id_number = r["cert_id_str"]
        if id_number is not None:
            id_number = id_number.strip() or None

        # expiry_date: parse yyyy-mm-dd string or leave None
        expiry_date = None
        if r["expiry_date"]:
            try:
                expiry_date = date.fromisoformat(str(r["expiry_date"])[:10])
            except ValueError:
                expiry_date = None

        # document_url: blank string -> NULL
        document_url = r["document"]
        if document_url is not None:
            document_url = document_url.strip() or None

        conn.execute(
            text(
                "INSERT INTO sevadar_certificate "
                "(id, sevadar_id, certificate_type_id, id_number, expiry_date, document_url, "
                "created_at, updated_at) "
                "VALUES (:id, :sid, :ctid, :id_num, :exp_dt, :doc, NOW(), NOW())"
            ),
            {
                "id": str(uuid.uuid4()),
                "sid": sid,
                "ctid": ct_uuid,
                "id_num": id_number,
                "exp_dt": expiry_date,
                "doc": document_url,
            },
        )
        certs_inserted += 1

lite.close()
print(f"legacy sevadar_cert rows:  {len(cert_rows)}")
print(f"sevadar_certs inserted:    {certs_inserted}")
print(f"sevadar_certs unmatched:   {certs_unmatched}")
