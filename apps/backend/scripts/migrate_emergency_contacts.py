"""Migrate legacy parent + emergency contact fields into emergency_contact.

Legacy sevadar had flat fields: emergency_contact_name/phone + contact_relationship_id
(FAMILY/FRIEND), and parent_1/2_name/number. These become unified emergency_contact
rows — parents as relationship=PARENT, the emergency contact as is_primary=True.

Idempotent. Run inside the app container:  python -m scripts.migrate_emergency_contacts
"""

import re
import sqlite3

from sqlmodel import Session, text

from app.core.database import engine
from app.models.base import new_uuid

REL = {"FAMILY": "FAMILY", "FRIEND": "FRIEND"}  # legacy code -> enum (else OTHER)

# Relationship specificity — when the same person appears in two legacy slots
# (e.g. a parent listed as BOTH the emergency contact and parent_1), keep the
# more informative label. PARENT/SPOUSE/SIBLING/CHILD beat the generic FAMILY/FRIEND.
SPECIFICITY = {
    "PARENT": 3,
    "SPOUSE": 3,
    "SIBLING": 3,
    "CHILD": 3,
    "FAMILY": 1,
    "FRIEND": 1,
    "OTHER": 0,
}


def nname(x: str | None) -> str:
    return " ".join((x or "").strip().lower().split())


def nphone(x: str | None) -> str:
    return re.sub(r"\D", "", x or "")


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
        {
            "id": new_uuid(),
            "sid": sid,
            "name": name[:100],
            "phone": phone,
            "rel": rel,
            "pri": 1 if primary else 0,
        },
    )
    count["n"] += 1


with Session(engine) as s:
    sevadar_by_key: dict[tuple, str] = {}
    for r in s.execute(
        text(
            "SELECT sv.id AS sid, m.first_name AS fn, m.mobile AS mob "
            "FROM sevadar sv JOIN sangat m ON m.id = sv.sangat_id"
        )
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
        # Collect raw candidates from the three legacy slots.
        cands = []  # (name, phone, rel, primary)
        if (r["ecn"] or "").strip():
            rel = REL.get((r["rel"] or "").strip().upper(), "OTHER")
            cands.append((r["ecn"], r["ecp"], rel, True))
        if (r["p1n"] or "").strip():
            cands.append((r["p1n"], r["p1p"], "PARENT", False))
        if (r["p2n"] or "").strip():
            cands.append((r["p2n"], r["p2p"], "PARENT", False))
        # Dedupe per person: legacy frequently stores the parent as BOTH the
        # emergency contact AND parent_1 (same name + phone), which would create
        # two rows. Merge same-name entries whose phones match (or one is blank):
        # primary = any, relationship = most specific, phone = first non-empty.
        merged: list[dict] = []
        for name, phone, rel, primary in cands:
            kn, kp = nname(name), nphone(phone)
            hit = next(
                (g for g in merged if g["kn"] == kn and (g["kp"] == kp or not g["kp"] or not kp)),
                None,
            )
            if hit is None:
                merged.append(
                    {
                        "kn": kn,
                        "kp": kp,
                        "name": name,
                        "phone": phone,
                        "rel": rel,
                        "primary": primary,
                    }
                )
                continue
            hit["primary"] = hit["primary"] or primary
            if not (hit["phone"] or "").strip() and (phone or "").strip():
                hit["phone"], hit["kp"] = phone, kp
            if SPECIFICITY.get(rel, 0) > SPECIFICITY.get(hit["rel"], 0):
                hit["rel"] = rel
        for g in merged:
            add(s, sid, g["name"], g["phone"], g["rel"], g["primary"])
    s.commit()

print(f"emergency contacts inserted: {count['n']}")
print(f"unmatched sevadars:          {unmatched}")
