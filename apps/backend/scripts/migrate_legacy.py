"""Migrate the legacy Django/SQLite SIMS database into the new SIMS schema.

Runs INSIDE the app container (has SQLModel + DB_URL env):

    docker compose exec -T app python scripts/migrate_legacy.py

Reads ./legacy_db.sqlite3 (mounted at /app/legacy_db.sqlite3), writes to DB_URL.
Idempotent: wipes target tables first, so it can be re-run safely.

Scope: this migrates the full breadth the CURRENT schema supports —
 centres, sangat people (+ primary address), sevadars, the seva-area hierarchy,
events, seva assignments, and the waitlist — across every centre.

Deferred (no target tables yet, or retired from v2 scope): emergency contacts,
certificates, documents, languages, ID cards, families, attendance,
tours. Sevadar weekday availability is retired (Decision 028 / Plan 24): do not
import ``sevamgmt_sevadar_availability``; ``scripts/migrate_availability.py``
is import-deny only.
"""

import os
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import text
from sqlmodel import Session

import app.models.rotation  # noqa: F401  (register rotation tables)
import app.models.user  # noqa: F401  (register user/role tables referenced by FKs)
from app.core.database import create_configured_engine
from app.models.base import new_uuid
from app.models.centre import AustralianState, Centre
from app.models.identifier_alias import IdentifierType
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.models.sangat import (
    AddressType,
    ContactPreference,
    GenderEnum,
    Sangat,
    SangatAddress,
    SangatStatus,
    TitleEnum,
)
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import Sevadar, SevdarStatus
from app.models.waitlist import TransportMode, WaitlistEntry, WaitlistStatus, WaitlistType
from app.services.audit_append_only import audit_log_mutation_window
from app.services.identifiers import create_external_alias, ensure_human_references
from app.services.qr_credentials import digest_token, legacy_card_number
from app.services.seva_service import EXCLUDED_AREA_NAMES

SQLITE_PATH = os.environ.get("LEGACY_DB", "/app/legacy_db.sqlite3")
DB_URL = os.environ["DB_URL"]
INVALID_DEMAND_COUNT_ERRORS = (InvalidOperation, TypeError, ValueError)

# ---------------------------------------------------------------------------
# Mapping helpers
# ---------------------------------------------------------------------------

CENTRE_CODES = {
    "Sydney": "SYD",
    "Melbourne": "MEL",
    "Melbourne Property": "MELP",
    "Perth": "PER",
    "Adelaide": "ADL",
    "Brisbane": "BNE",
    "Darwin": "DRW",
    "Hobart": "HBA",
    "Launceston": "LST",
    "Berry": "BER",
    "Coffs Harbour": "COF",
    "Griffith": "GRI",
    "Newcastle": "NEW",
    "Canberra": "CAN",
}


def allocate_centre_code(name: str, used: set[str]) -> str:
    """Return a unique centre code up to 10 characters."""
    preferred = CENTRE_CODES.get(name)
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    initials = "".join(part[0] for part in name.split() if part).upper()
    if initials:
        candidates.append(initials[:10])
    compact = "".join(character for character in name.upper() if character.isalnum())
    if compact:
        candidates.append(compact[:3])
        candidates.append(compact[:10])
    for candidate in candidates:
        if candidate and candidate not in used:
            used.add(candidate)
            return candidate
    base = (preferred or compact[:3] or "CTR")[:7]
    for suffix in range(2, 100):
        candidate = f"{base}{suffix}"[:10]
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise RuntimeError(f"unable to allocate unique centre code for {name!r}")


def parse_date(v):
    if not v:
        return None
    if isinstance(v, (date, datetime)):
        return v.date() if isinstance(v, datetime) else v
    s = str(v)[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def map_gender(sd):
    if not sd:
        return None
    s = sd.strip().lower()
    if s.startswith("female"):
        return GenderEnum.F
    if s.startswith("male"):
        return GenderEnum.M
    return GenderEnum.U


def map_title(sd):
    return {"Mr": TitleEnum.MR, "Mrs": TitleEnum.MRS, "Ms": TitleEnum.MS, "Dr": TitleEnum.DR}.get(
        (sd or "").strip(), TitleEnum.OTHER
    )


def map_sangat_status(fv):
    return {
        "SACTIVE": SangatStatus.ACTIVE,
        "SINACTI": SangatStatus.INACTIVE,
        "OPTOUT": SangatStatus.INACTIVE,
        "LEFTCO": SangatStatus.MOVED,
        "MOVEINT": SangatStatus.MOVED,
    }.get(fv, SangatStatus.ACTIVE)


def map_sevadar_status(fv):
    return {
        "ACTIVE": SevdarStatus.ACTIVE,
        "BLOCK": SevdarStatus.BLOCKED,
        "CLOSED": SevdarStatus.INACTIVE,
        "INACTIV": SevdarStatus.INACTIVE,
        "ONBREAK": SevdarStatus.INACTIVE,
        "DRAFT": SevdarStatus.PENDING,
    }.get(fv, SevdarStatus.PENDING)


def map_seva_status(fv):
    return {
        "ACTV": SevaStatus.ACTIVE,
        "CLOSD": SevaStatus.CLOSED,
        "INACTV": SevaStatus.INACTIVE,
        "P2014": SevaStatus.INACTIVE,
    }.get(fv, SevaStatus.ACTIVE)


def map_seva_role(fv):
    return {
        "SEVADAR": SevaRole.SEVADAR,
        "HSEVADR": SevaRole.LEAD,
        "2ND_INC": SevaRole.ASSISTANT_COORDINATOR,
        "RELISVDR": SevaRole.SEVADAR,
        "EXTCNTR": SevaRole.SEVADAR,
    }.get(fv, SevaRole.COORDINATOR if fv else SevaRole.SEVADAR)


def map_transport(fv):
    return {"CAR": TransportMode.OWN_CAR, "TRAIN": TransportMode.PUBLIC}.get(fv)


def map_waitlist_status(fv):
    return {
        "ALLOCTD": WaitlistStatus.ACCEPTED,
        "CANCLD": WaitlistStatus.DECLINED,
        "COMMINT": WaitlistStatus.CONTACTED,
        "INTRSTD": WaitlistStatus.WAITING,
        "REDYALC": WaitlistStatus.WAITING,
        "RELISTD": WaitlistStatus.WAITING,
    }.get(fv, WaitlistStatus.WAITING)


def map_contact_pref(v):
    if v is None:
        return ContactPreference.UNSPECIFIED
    return ContactPreference.YES if v else ContactPreference.NO


def new_id():
    return new_uuid()


def validate_legacy_qr_tokens(lite: sqlite3.Connection) -> None:
    """Reject QR data before wiping target tables or starting target writes."""
    seen: set[tuple[str, str]] = set()
    card_numbers: dict[tuple[str, str], str] = {}
    rows = lite.execute(
        """
        SELECT s.id, s.qr_code, p.centre_id
        FROM sevamgmt_sevadar s
        JOIN sangat_person p ON p.id = s.person_id
        """
    )
    for row in rows:
        qr = (row["qr_code"] or "").strip()
        if not qr:
            continue
        if len(qr) > 64:
            raise RuntimeError(
                f"Legacy QR token exceeds 64 characters: centre={row['centre_id']} "
                f"sevadar={row['id']}"
            )
        key = (str(row["centre_id"]), qr)
        if key in seen:
            raise RuntimeError(
                f"Duplicate legacy QR token requires review: centre={row['centre_id']} "
                f"sevadar={row['id']}"
            )
        seen.add(key)
        card_number = legacy_card_number(qr)
        if card_number is None:
            continue
        if card_number != str(row["id"]):
            raise RuntimeError(
                f"Legacy QR card number does not match sevadar ID: "
                f"centre={row['centre_id']} sevadar={row['id']} card_number={card_number}"
            )
        number_key = (str(row["centre_id"]), card_number)
        previous_token = card_numbers.get(number_key)
        if previous_token is not None and previous_token != qr:
            raise RuntimeError(
                f"Duplicate legacy card number requires review: "
                f"centre={row['centre_id']} card_number={card_number}"
            )
        card_numbers[number_key] = qr


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

WIPE_ORDER = [
    "rotation_lead_feedback",
    "rotation_proposal",
    "rotation_cycle",
    "waitlist_contact_attempt",
    "waitlist_seva_restriction",
    "waitlist_entry",
    "waitlist_type",
    "seva_demand",
    "seva",
    "event",
    "seva_area",
    "event_type",
    "sangat_address",
    "external_identifier_alias",
    "identifier_namespace",
    "qr_credential",
    "sevadar",
    "sangat",
    "centre",
]


def main():
    lite = sqlite3.connect(SQLITE_PATH)
    lite.row_factory = sqlite3.Row
    engine = create_configured_engine(DB_URL)

    # Preload Codes: field_value -> short_description
    code_desc = {}
    for r in lite.execute("SELECT field_value, short_description FROM configmgmt_codes"):
        code_desc[r["field_value"]] = r["short_description"]

    validate_legacy_qr_tokens(lite)

    with engine.begin() as conn:
        with audit_log_mutation_window(conn):
            conn.execute(text("UPDATE audit_log SET centre_id = NULL WHERE centre_id IS NOT NULL"))
        for t in WIPE_ORDER:
            conn.execute(text(f"DELETE FROM {t}"))

    counts = {}
    with Session(engine) as db:
        # --- Centres ---
        centre_map = {}
        centre_state = {}
        rows = lite.execute("""
            SELECT c.centre_id, c.centre_name, c.notes, a.street_address,
                   a.suburb, a.state_id, a.pin
            FROM configmgmt_centre c
            LEFT JOIN configmgmt_address a ON a.address_id = c.centre_address_id
        """).fetchall()
        centre_codes_used: set[str] = set()
        for r in rows:
            cid = new_id()
            name = r["centre_name"].strip().title()
            state = r["state_id"] if r["state_id"] in AustralianState.__members__ else None
            centre_map[r["centre_id"]] = cid
            centre_state[r["centre_id"]] = state
            db.add(
                Centre(
                    id=cid,
                    name=name,
                    code=allocate_centre_code(name, centre_codes_used),
                    state=AustralianState(state) if state else None,
                    street_address=r["street_address"],
                    suburb=r["suburb"],
                    postcode=str(r["pin"])[:4] if r["pin"] else None,
                    is_active=True,
                    notes=r["notes"],
                )
            )
        db.commit()
        counts["centre"] = len(centre_map)

        # --- Event types (from Codes 'Event Type') ---
        et_map = {}
        for r in lite.execute(
            "SELECT field_value, short_description FROM configmgmt_codes "
            "WHERE field_name='Event Type'"
        ):
            eid = new_id()
            et_map[r["field_value"]] = eid
            db.add(
                EventType(
                    id=eid, code=r["field_value"][:20], name=r["short_description"], is_active=True
                )
            )
        db.commit()

        def ensure_et(fv):
            if fv not in et_map:
                eid = new_id()
                et_map[fv] = eid
                db.add(
                    EventType(
                        id=eid, code=str(fv)[:20], name=code_desc.get(fv, str(fv)), is_active=True
                    )
                )
                db.commit()
            return et_map[fv]

        # --- Seva-area hierarchy (category > area > sub-area) ---
        cat_nodes = {}  # (et_fv, cat_fv) -> uuid
        area_nodes = {}  # (et_fv, cat_fv, area_fv) -> uuid
        leaf_map = {}  # seva_area_detail.id -> uuid
        leaf_event_type: dict[int, str] = {}
        used_codes = set()

        def uniq_code(base):
            code = base[:30]
            i = 1
            while code in used_codes:
                suffix = f"~{i}"
                code = base[: 30 - len(suffix)] + suffix
                i += 1
            used_codes.add(code)
            return code

        details = lite.execute("""
            SELECT id, event_type_id, category_id, seva_area_id, seva_sub_area
            FROM sevamgmt_seva_area_detail
        """).fetchall()
        for d in details:
            et_fv, cat_fv, area_fv = d["event_type_id"], d["category_id"], d["seva_area_id"]
            et_id = ensure_et(et_fv)
            # depth 0 — category
            ck = (et_fv, cat_fv)
            if ck not in cat_nodes:
                nid = new_id()
                cat_nodes[ck] = nid
                db.add(
                    SevaArea(
                        id=nid,
                        parent_id=None,
                        event_type_id=et_id,
                        name=code_desc.get(cat_fv, str(cat_fv)),
                        code=uniq_code(f"{et_fv}.{cat_fv}"),
                        depth=0,
                        is_active=True,
                    )
                )
            # depth 1 — area
            ak = (et_fv, cat_fv, area_fv)
            if ak not in area_nodes:
                nid = new_id()
                area_nodes[ak] = nid
                db.add(
                    SevaArea(
                        id=nid,
                        parent_id=cat_nodes[ck],
                        event_type_id=et_id,
                        name=code_desc.get(area_fv, str(area_fv)),
                        code=uniq_code(f"{et_fv}.{cat_fv}.{area_fv}"),
                        depth=1,
                        is_active=True,
                    )
                )
            # depth 2 — sub-area (leaf = the seva_area_detail row)
            leaf_id = new_id()
            leaf_map[d["id"]] = leaf_id
            leaf_event_type[d["id"]] = et_id
            db.add(
                SevaArea(
                    id=leaf_id,
                    parent_id=area_nodes[ak],
                    event_type_id=et_id,
                    name=(d["seva_sub_area"] or code_desc.get(area_fv, "")),
                    code=uniq_code(f"SAD{d['id']}"),
                    depth=2,
                    is_active=True,
                )
            )
        db.commit()
        counts["seva_area"] = len(cat_nodes) + len(area_nodes) + len(leaf_map)

        # --- Events ---
        event_map = {}
        event_scope: dict[int, tuple[str, str]] = {}
        for r in lite.execute(
            "SELECT id, name, type_id, centre_id, start_date, end_date FROM sevamgmt_event"
        ):
            if r["centre_id"] not in centre_map:
                continue
            eid = new_id()
            event_map[r["id"]] = eid
            event_type_id = ensure_et(r["type_id"])
            event_scope[r["id"]] = (centre_map[r["centre_id"]], event_type_id)
            db.add(
                Event(
                    id=eid,
                    centre_id=centre_map[r["centre_id"]],
                    event_type_id=event_type_id,
                    name=r["name"][:200],
                    start_date=parse_date(r["start_date"]),
                    end_date=parse_date(r["end_date"]),
                    is_active=True,
                )
            )
        db.commit()
        counts["event"] = len(event_map)

        # --- Sangat people (+ primary address) ---
        sangat_map = {}
        sangat_centre_map = {}
        addr_count = 0
        persons = lite.execute("""
            SELECT p.id, p.first_name, p.middle_name, p.last_name, p.nick_name,
                   p.gender_id, p.title_id, p.centre_id, p.mobile, p.home_phone,
                   p.status_id, p.comments, p.contact_preference,
                   a.street_address, a.suburb, a.state_id, a.pin
            FROM sangat_person p
            LEFT JOIN configmgmt_address a ON a.address_id = p.address_id
        """).fetchall()
        for i, r in enumerate(persons, 1):
            if r["centre_id"] not in centre_map:
                continue
            mid = new_id()
            sangat_map[r["id"]] = mid
            sangat_centre_map[r["id"]] = centre_map[r["centre_id"]]
            db.add(
                Sangat(
                    id=mid,
                    centre_id=centre_map[r["centre_id"]],
                    first_name=(r["first_name"] or None),
                    last_name=(r["last_name"] or None),
                    middle_name=r["middle_name"],
                    preferred_name=r["nick_name"],
                    gender=map_gender(code_desc.get(r["gender_id"])),
                    title=map_title(code_desc.get(r["title_id"])),
                    mobile=r["mobile"],
                    alt_phone=r["home_phone"],
                    status=map_sangat_status(r["status_id"]),
                    contact_preference=map_contact_pref(r["contact_preference"]),
                    comments=r["comments"],
                )
            )
            if r["suburb"]:
                addr_count += 1
                st = r["state_id"] if r["state_id"] in AustralianState.__members__ else None
                db.add(
                    SangatAddress(
                        id=new_id(),
                        sangat_id=mid,
                        address_type=AddressType.HOME,
                        street_address=r["street_address"],
                        suburb=r["suburb"],
                        state=AustralianState(st) if st else None,
                        postcode=str(r["pin"])[:4] if r["pin"] else None,
                        is_primary=True,
                    )
                )
            if i % 1000 == 0:
                db.commit()
        db.commit()
        counts["sangat"] = len(sangat_map)
        counts["sangat_address"] = addr_count

        # --- Sevadars ---
        sevadar_map = {}
        sevadar_person = {}
        sevadar_centre_map: dict[str, str] = {}
        qr_seen: set[tuple[str, str]] = set()
        for i, r in enumerate(
            lite.execute("""
            SELECT id, person_id, status_id, birth_year, year_initiated, initiated,
                   current_occupation, previous_occupation, relevant_experience,
                   induction_completed, qr_code, general_comments, verified, last_verify_date
            FROM sevamgmt_sevadar
        """).fetchall(),
            1,
        ):
            if r["person_id"] not in sangat_map:
                continue
            sid = new_id()
            sevadar_map[r["id"]] = sid
            sevadar_person[r["id"]] = r["person_id"]
            centre_id = sangat_centre_map[r["person_id"]]
            sevadar_centre_map[sid] = centre_id
            qr = (r["qr_code"] or "").strip()
            qr_key = (centre_id, qr)
            if len(qr) > 64:
                raise RuntimeError(
                    f"Legacy QR token exceeds 64 characters: centre={centre_id} sevadar={r['id']}"
                )
            elif qr and qr_key in qr_seen:
                raise RuntimeError(
                    f"Duplicate legacy QR token requires review: "
                    f"centre={centre_id} sevadar={r['id']}"
                )
            elif not qr:
                qr = None
            else:
                qr_seen.add(qr_key)
            legacy_id = int(r["id"]) if str(r["id"]).isdigit() else None
            issued_at = datetime.now(UTC)
            db.add(
                Sevadar(
                    id=sid,
                    sangat_id=sangat_map[r["person_id"]],
                    legacy_sevadar_id=legacy_id,
                    status=map_sevadar_status(r["status_id"]),
                    birth_year=r["birth_year"],
                    year_initiated=r["year_initiated"],
                    is_initiated=bool(r["initiated"]),
                    current_occupation=r["current_occupation"],
                    previous_occupation=r["previous_occupation"],
                    relevant_experience_yrs=r["relevant_experience"],
                    induction_completed=bool(r["induction_completed"]),
                    general_comments=r["general_comments"],
                    verified=bool(r["verified"]),
                    last_verified_at=parse_date(r["last_verify_date"]),
                )
            )
            db.flush()
            if qr:
                db.add(
                    QrCredential(
                        id=new_id(),
                        sevadar_id=sid,
                        centre_id=centre_id,
                        token_digest=digest_token(qr),
                        kind=QrCredentialKind.LEGACY,
                        status=QrCredentialStatus.ACTIVE,
                        active_key=sid,
                        issued_at=issued_at,
                    )
                )
                db.flush()
                create_external_alias(
                    db,
                    source_system="legacy_import",
                    namespace="qr",
                    identifier_type=IdentifierType.CARD_CODE,
                    entity_type="sevadar",
                    external_id=qr,
                    site_scope=centre_id,
                    entity_uuid=sid,
                    valid_from=issued_at,
                    source_row=str(r["id"]),
                    migration_run="legacy_import",
                    provenance={"source": "sevamgmt_sevadar.qr_code"},
                )
                card_number = legacy_card_number(qr)
                create_external_alias(
                    db,
                    source_system="legacy_import",
                    namespace="qr",
                    identifier_type=(
                        IdentifierType.CARD_NUMBER
                        if card_number is not None
                        else IdentifierType.CARD_CODE_DIGEST
                    ),
                    entity_type="sevadar",
                    external_id=card_number or digest_token(qr),
                    site_scope=centre_id,
                    entity_uuid=sid,
                    valid_from=issued_at,
                    source_row=str(r["id"]),
                    migration_run="legacy_import",
                    provenance={
                        "source": "sevamgmt_sevadar.qr_code",
                        "derived_from": "CARD_CODE",
                    },
                )
            if legacy_id is not None:
                db.flush()
                create_external_alias(
                    db,
                    source_system="legacy_import",
                    namespace="sevadar",
                    identifier_type=IdentifierType.LEGACY,
                    entity_type="sevadar",
                    external_id=str(legacy_id),
                    site_scope=centre_id,
                    entity_uuid=sid,
                    source_row=str(r["id"]),
                    migration_run="legacy_import",
                    provenance={"source": "sevamgmt_sevadar.id"},
                )
            if i % 1000 == 0:
                db.commit()
        db.commit()
        counts["sevadar"] = len(sevadar_map)

        # --- Seva assignments ---
        seva_n = 0
        skipped = 0
        scope_skipped = 0
        for i, r in enumerate(
            lite.execute("""
            SELECT sevadar_id, event_id, assigned_team_id, role_id, status_id,
                   start_date, end_date, comments
            FROM sevamgmt_seva
        """).fetchall(),
            1,
        ):
            if (
                r["sevadar_id"] not in sevadar_map
                or r["event_id"] not in event_map
                or r["assigned_team_id"] not in leaf_map
            ):
                skipped += 1
                continue
            event_centre, event_type_id = event_scope[r["event_id"]]
            area_event_type_id = leaf_event_type[r["assigned_team_id"]]
            sevadar_id = sevadar_map[r["sevadar_id"]]
            if (
                event_centre != sevadar_centre_map[sevadar_id]
                or event_type_id != area_event_type_id
            ):
                scope_skipped += 1
                continue
            db.add(
                Seva(
                    id=new_id(),
                    sevadar_id=sevadar_id,
                    event_id=event_map[r["event_id"]],
                    seva_area_id=leaf_map[r["assigned_team_id"]],
                    role=map_seva_role(r["role_id"]),
                    status=map_seva_status(r["status_id"]),
                    start_date=parse_date(r["start_date"]),
                    end_date=parse_date(r["end_date"]),
                    comments=r["comments"],
                )
            )
            seva_n += 1
            if i % 1000 == 0:
                db.commit()
        db.commit()
        counts["seva"] = seva_n
        counts["seva_skipped"] = skipped
        counts["seva_scope_skipped"] = scope_skipped

        # --- Seva demand (legacy SevaDemand → seva_demand) ---
        # Preserve required_count / notes only. Never invent allocated history.
        demand_table = None
        for candidate in (
            "sevamgmt_seva_demand",
            "sevamgmt_sevademand",
            "sevamgmt_demand",
        ):
            row = lite.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (candidate,),
            ).fetchone()
            if row:
                demand_table = candidate
                break
        demand_n = 0
        demand_skipped = 0
        demand_collisions = 0
        demand_invalid_targets = 0
        demand_invalid_counts = 0
        demand_notes_skipped = 0
        seen_demand_keys: set[tuple[str, str]] = set()
        if demand_table is None:
            counts["seva_demand"] = 0
            counts["seva_demand_skipped"] = 0
            counts["seva_demand_collisions"] = 0
            counts["seva_demand_invalid_targets"] = 0
            counts["seva_demand_invalid_counts"] = 0
            counts["seva_demand_notes_skipped"] = 0
            counts["seva_demand_source"] = "missing"
        else:
            cols = {r[1] for r in lite.execute(f"PRAGMA table_info({demand_table})").fetchall()}
            # Legacy column aliases observed / expected across Django models.
            event_col = next((c for c in ("event_id", "event_id_id", "event") if c in cols), None)
            leaf_col = next(
                (
                    c
                    for c in (
                        "seva_area_detail_id",
                        "assigned_team_id",
                        "seva_area_id",
                        "team_id",
                    )
                    if c in cols
                ),
                None,
            )
            count_col = next(
                (
                    c
                    for c in ("required_count", "demand", "quantity", "count", "required")
                    if c in cols
                ),
                None,
            )
            notes_col = next(
                (c for c in ("notes", "comments", "remark", "description") if c in cols),
                None,
            )
            if not event_col or not leaf_col or not count_col:
                counts["seva_demand"] = 0
                counts["seva_demand_skipped"] = 0
                counts["seva_demand_collisions"] = 0
                counts["seva_demand_invalid_targets"] = 0
                counts["seva_demand_invalid_counts"] = 0
                counts["seva_demand_notes_skipped"] = 0
                counts["seva_demand_source"] = f"{demand_table}:unmapped_columns"
            else:
                select_cols = [event_col, leaf_col, count_col]
                if notes_col:
                    select_cols.append(notes_col)
                for r in lite.execute(
                    f"SELECT {', '.join(select_cols)} FROM {demand_table}"
                ).fetchall():
                    legacy_event = r[event_col]
                    legacy_leaf = r[leaf_col]
                    if legacy_event not in event_map or legacy_leaf not in leaf_map:
                        demand_invalid_targets += 1
                        demand_skipped += 1
                        continue
                    new_event_id = event_map[legacy_event]
                    new_leaf_id = leaf_map[legacy_leaf]
                    target_event = db.get(Event, new_event_id)
                    target_leaf = db.get(SevaArea, new_leaf_id)
                    target_parent = (
                        db.get(SevaArea, target_leaf.parent_id)
                        if target_leaf is not None and target_leaf.parent_id
                        else None
                    )
                    target_root = (
                        db.get(SevaArea, target_parent.parent_id)
                        if target_parent is not None and target_parent.parent_id
                        else None
                    )
                    hierarchy = (target_leaf, target_parent, target_root)
                    excluded_target = any(
                        node is not None
                        and (
                            node.name in EXCLUDED_AREA_NAMES or "ATTE" in (node.code or "").upper()
                        )
                        for node in hierarchy
                    )
                    valid_hierarchy = (
                        target_leaf is not None
                        and target_parent is not None
                        and target_root is not None
                        and target_leaf.depth == 2
                        and target_parent.depth == 1
                        and target_root.depth == 0
                        and all(node.is_active for node in hierarchy)
                        and target_leaf.event_type_id == target_parent.event_type_id
                        and target_parent.event_type_id == target_root.event_type_id
                    )
                    if (
                        target_event is None
                        or not target_event.is_active
                        or target_leaf is None
                        or not target_leaf.is_active
                        or target_event.event_type_id != target_leaf.event_type_id
                        or not valid_hierarchy
                        or excluded_target
                    ):
                        demand_invalid_targets += 1
                        demand_skipped += 1
                        continue
                    key = (new_event_id, new_leaf_id)
                    if key in seen_demand_keys:
                        demand_collisions += 1
                        continue
                    raw_count = r[count_col]
                    if raw_count is None:
                        demand_invalid_counts += 1
                        demand_skipped += 1
                        continue
                    try:
                        numeric_count = Decimal(str(raw_count))
                    except INVALID_DEMAND_COUNT_ERRORS:
                        demand_invalid_counts += 1
                        demand_skipped += 1
                        continue
                    if (
                        not numeric_count.is_finite()
                        or numeric_count != numeric_count.to_integral_value()
                        or numeric_count < 0
                        or numeric_count > 2_147_483_647
                    ):
                        demand_invalid_counts += 1
                        demand_skipped += 1
                        continue
                    required = int(numeric_count)
                    notes = None
                    if notes_col:
                        notes_val = r[notes_col]
                        if notes_val is not None:
                            notes = str(notes_val)
                            if len(notes) > 255:
                                demand_notes_skipped += 1
                                demand_skipped += 1
                                continue
                    seen_demand_keys.add(key)
                    db.add(
                        SevaDemand(
                            id=new_id(),
                            event_id=new_event_id,
                            seva_area_id=new_leaf_id,
                            required_count=required,
                            notes=notes,
                        )
                    )
                    demand_n += 1
                db.commit()
                counts["seva_demand"] = demand_n
                counts["seva_demand_skipped"] = demand_skipped
                counts["seva_demand_collisions"] = demand_collisions
                counts["seva_demand_invalid_targets"] = demand_invalid_targets
                counts["seva_demand_invalid_counts"] = demand_invalid_counts
                counts["seva_demand_notes_skipped"] = demand_notes_skipped
                counts["seva_demand_source"] = demand_table

        # --- Waitlist ---
        wl_type_id = new_id()
        db.add(WaitlistType(id=wl_type_id, code="SATSANG", name="Satsang Seva", centre_id=None))
        db.commit()

        wl_n = 0
        seen_sangat = set()
        for pos, r in enumerate(
            lite.execute("""
            SELECT w.sevadar_id, w.can_reach_on_time, w.transport_id, w.family_dependent,
                   w.family_arrangement, w.caller_comments, w.caller_attempts,
                   w.original_waitlist_on, w.revised_waitlist_on, w.available, w.status_id
            FROM sevamgmt_waitlist w
        """).fetchall(),
            1,
        ):
            if r["sevadar_id"] not in sevadar_map:
                continue
            person_id = sevadar_person.get(r["sevadar_id"])
            sangat_id = sangat_map.get(person_id)
            if not sangat_id or sangat_id in seen_sangat:
                continue
            seen_sangat.add(sangat_id)
            # Centre = the sangat person's centre (look up person row)
            prow = lite.execute(
                "SELECT centre_id FROM sangat_person WHERE id=?", (person_id,)
            ).fetchone()
            centre_id = centre_map.get(prow["centre_id"]) if prow else None
            if not centre_id:
                continue
            notes = r["caller_comments"]
            if r["caller_attempts"]:
                pre = f"[{r['caller_attempts']} contact attempt(s)] "
                notes = pre + (notes or "")
            db.add(
                WaitlistEntry(
                    id=new_id(),
                    sangat_id=sangat_id,
                    waitlist_type_id=wl_type_id,
                    centre_id=centre_id,
                    position=pos,
                    status=map_waitlist_status(r["status_id"]),
                    can_reach_on_time=(
                        None if r["can_reach_on_time"] is None else bool(r["can_reach_on_time"])
                    ),
                    transport_mode=map_transport(r["transport_id"]),
                    has_family_dependent=(
                        None if r["family_dependent"] is None else bool(r["family_dependent"])
                    ),
                    family_arrangement=r["family_arrangement"],
                    original_waitlisted_at=parse_date(r["original_waitlist_on"]) or date.today(),
                    revised_waitlisted_at=parse_date(r["revised_waitlist_on"]),
                    is_available=(None if r["available"] is None else bool(r["available"])),
                    notes=notes,
                )
            )
            wl_n += 1
        db.commit()
        counts["waitlist_entry"] = wl_n

        ensure_human_references(db, writer_id="legacy-import")
        db.commit()

    lite.close()

    print("\n=== Migration complete ===")
    for k in [
        "centre",
        "seva_area",
        "event",
        "sangat",
        "sangat_address",
        "sevadar",
        "seva",
        "seva_skipped",
        "seva_scope_skipped",
        "seva_demand",
        "seva_demand_skipped",
        "seva_demand_collisions",
        "seva_demand_invalid_targets",
        "seva_demand_invalid_counts",
        "seva_demand_notes_skipped",
        "seva_demand_source",
        "waitlist_entry",
    ]:
        print(f"  {k:24s} {counts.get(k, 0)}")


if __name__ == "__main__":
    main()
