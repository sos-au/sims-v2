"""Migrate legacy parent + emergency contact fields into emergency_contact.

Legacy sevadar had flat fields: emergency_contact_name/phone + contact_relationship_id
(FAMILY/FRIEND), and parent_1/2_name/number. These become unified emergency_contact
rows — parents as relationship=PARENT, the emergency contact as is_primary=True.

Idempotent. Run inside the app container:  python -m scripts.migrate_emergency_contacts
"""
import sqlite3
import uuid

from sqlmodel import Session, text

from app.core.database import engine

REL = {"FAMILY": "FAMILY", "FRIEND": "FRIEND"}  # legacy code -> enum (else OTHER)

lite = sqlite3.connect("legacy_db.sqlite3")
lite.row_factory = sqlite3.Row

count = {"n": 0}


def add(s, sid, name, phone, rel, primary):
    name = (name or "").strip()
    if not name:  # a contact must have a name
        return
    phone = (phone or "").strip()[:20] or None
    s.execute(
        text(
            "INSERT INTO emergency_contact "
            "(id, sevadar_id, name, phone, relationship, is_primary, created_at, updated_at) "
            "VALUES (:id, :sid, :name, :phone, :rel, :pri, NOW(), NOW())"
        ),
        {"id": str(uuid.uuid4()), "sid": sid, "name": name[:100],
         "phone": phone, "rel": rel, "pri": 1 if primary else 0},
    )
    count["n"] += 1


with Session(engine) as s:
    sevadar_by_key: dict[tuple, str] = {}
    for r in s.execute(
        text("SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob "
             "FROM sevadar sv JOIN member m ON m.id = sv.member_id")
    ):
        sevadar_by_key[(r.fn, r.mob)] = r.sid

    s.execute(text("DELETE FROM emergency_contact"))
    unmatched = 0

    for r in lite.execute(
        "SELECT p.first_name AS fn, p.mobile AS mob, "
        "sv.emergency_contact_name AS ecn, sv.emergency_contact_phone AS ecp, "
        "sv.contact_relationship_id AS rel, "
        "sv.parent_1_name AS p1n, sv.parent_1_number AS p1p, "
        "sv.parent_2_name AS p2n, sv.parent_2_number AS p2p "
        "FROM sevamgmt_sevadar sv JOIN sangat_person p ON p.id = sv.person_id"
    ):
        sid = sevadar_by_key.get((r["fn"], r["mob"]))
        if not sid:
            unmatched += 1
            continue
        if (r["ecn"] or "").strip():
            rel = REL.get((r["rel"] or "").strip().upper(), "OTHER")
            add(s, sid, r["ecn"], r["ecp"], rel, True)
        if (r["p1n"] or "").strip():
            add(s, sid, r["p1n"], r["p1p"], "PARENT", False)
        if (r["p2n"] or "").strip():
            add(s, sid, r["p2n"], r["p2p"], "PARENT", False)
    s.commit()

print(f"emergency contacts inserted: {count['n']}")
print(f"unmatched sevadars:          {unmatched}")
