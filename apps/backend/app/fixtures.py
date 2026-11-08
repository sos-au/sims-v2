"""Deterministic reference and demo fixture seeding."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, inspect
from sqlmodel import Session, col, select

from app.core.config import settings
from app.core.database import engine
from app.models.base import AuditBase
from app.models.centre import AustralianState, Centre, CentreClassification, CentreHierarchyRole
from app.models.database_centre import DatabaseCentre
from app.models.dev_fixture import DevFixtureMarker
from app.models.family import Family, FamilySangat
from app.models.id_card import IdCard, IdCardEventSource
from app.models.identifier_alias import IdentifierType
from app.models.qr_credential import (
    QrCredential,
    QrCredentialKind,
    QrCredentialRevocationReason,
    QrCredentialStatus,
)
from app.models.role_enum import Role as RoleEnum
from app.models.role_enum import role_id
from app.models.rotation import (
    CycleStatus,
    ProposalAction,
    ProposalStatus,
    RotationCycle,
    RotationProposal,
)
from app.models.sangat import (
    AddressType,
    ContactPreference,
    GenderEnum,
    Sangat,
    SangatAddress,
    SangatStatus,
)
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import (
    CertificateType,
    Language,
    Sevadar,
    SevadarLanguage,
    SevadarStatus,
)
from app.models.sevadar_document import SevadarDocumentType
from app.models.suburb import Suburb
from app.models.user import IdentityAccount, LocalCredential, User, UserCentreRole
from app.models.waitlist import (
    ContactMethod,
    ContactOutcome,
    TransportMode,
    WaitlistContactAttempt,
    WaitlistEntry,
    WaitlistStatus,
    WaitlistType,
)
from app.services.auth import seed_rbac
from app.services.card_ids import assign_card_id
from app.services.catalogue_codes import (
    generate_certificate_type_code,
    generate_document_type_code,
)
from app.services.id_cards import create_initial_card
from app.services.identifiers import (
    create_external_alias,
    ensure_human_references,
    format_simsv1_card_id,
)
from app.services.local_auth import (
    LOCAL_ISSUER,
    PASSWORD_ITERATIONS,
    canonical_email,
    canonical_username,
    validate_password_policy,
)
from app.services.qr_credentials import legacy_card_number
from app.services.seva_area_taxonomy import (
    generate_event_type_code,
    generate_seva_area_code,
)

FIXTURE_MARKER = "SIMS_DEMO_FIXTURE"
FIXTURE_SEED_VERSION = "2026.08.10"
FIXTURE_CREATED_AT = datetime(2026, 7, 28, 0, 0, 0)
FIXTURE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "sims:fixture")
# Keep persisted fixture UUIDs stable across the domain rename.
SANGAT_FIXTURE_KIND = "member"
SANGAT_ADDRESS_FIXTURE_KIND = "member-address"
FAMILY_SANGAT_FIXTURE_KIND = "family-member"
FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"
SYNTHETIC_PROFILES_FIXTURE = FIXTURE_ROOT / "demo" / "synthetic_profiles.json"
LEGACY_CONFIGURATION_FIXTURE = FIXTURE_ROOT / "reference" / "legacy_configuration.json"
RESERVED_PHONE_E164_PREFIX = "61491570"
RESERVED_PHONE_LOCAL_PREFIX = "0491570"
RESERVED_PHONE_MIN_SUFFIX = 6
RESERVED_PHONE_MAX_SUFFIX = 99


def fixture_id(kind: str, key: str) -> str:
    return str(uuid.uuid5(FIXTURE_NAMESPACE, f"{kind}:{key}"))


def sangat_fixture_id(key: str) -> str:
    return fixture_id(SANGAT_FIXTURE_KIND, key)


def sangat_address_fixture_id(key: str) -> str:
    return fixture_id(SANGAT_ADDRESS_FIXTURE_KIND, key)


def family_sangat_fixture_id(key: str) -> str:
    return fixture_id(FAMILY_SANGAT_FIXTURE_KIND, key)


def _read_fixture(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def _read_demo_operational_fixture() -> dict[str, Any]:
    payload = _read_fixture(FIXTURE_ROOT / "demo" / "operational.json")
    synthetic = _read_fixture(SYNTHETIC_PROFILES_FIXTURE)
    _validate_synthetic_profile_payload(synthetic)
    for section in ("sangats", "families", "sevadars"):
        payload.setdefault(section, []).extend(synthetic.get(section, []))
    payload["expected_counts"] = _expected_operational_counts(payload)
    return payload


def _validate_synthetic_profile_payload(payload: dict[str, Any]) -> None:
    provenance = payload.get("provenance", {})
    if provenance.get("source") != "synthetic" or provenance.get("production_data") is not False:
        raise ValueError("additional demo profiles must be synthetic and production_data=false")
    if not all(
        len(payload.get(section, [])) == 30 for section in ("sangats", "families", "sevadars")
    ):
        raise ValueError("additional demo fixture must contain 30 Sangat, family and Sevadar rows")
    sangat_keys = {str(row["key"]) for row in payload["sangats"]}
    for row in payload["sangats"]:
        _require_allowed_fields(
            row,
            {
                "key",
                "centre_code",
                "first_name",
                "last_name",
                "preferred_name",
                "gender",
                "mobile",
                "contact_preference",
                "comments",
                "address",
            },
            f"synthetic Sangat {row['key']}",
        )
        if not str(row["key"]).startswith("synthetic-"):
            raise ValueError("additional demo Sangat key is not synthetic")
        if not str(row["first_name"]).strip() or not str(row["last_name"]).strip():
            raise ValueError("additional demo Sangat name is empty")
        if not str(row["comments"]).startswith("Synthetic demo profile"):
            raise ValueError("additional demo Sangat comment is not synthetic")
        address = row.get("address")
        if not isinstance(address, dict):
            raise ValueError("additional demo Sangat address is not synthetic")
        _require_allowed_fields(address, {"suburb", "state", "postcode"}, f"{row['key']} address")
        if not all(str(address[field]).strip() for field in ("suburb", "state", "postcode")):
            raise ValueError("additional demo Sangat address is not synthetic")
        _assert_demo_phone(row.get("mobile"), f"synthetic Sangat {row['key']}")
    for row in payload["families"]:
        _require_allowed_fields(
            row,
            {"key", "centre_code", "suburb", "state", "postcode", "comments", "sangats"},
            f"synthetic family {row['key']}",
        )
        if not str(row["key"]).startswith("synthetic-") or not str(row["suburb"]).strip():
            raise ValueError("additional demo family data is not synthetic")
        if not str(row["comments"]).startswith("Synthetic demo family"):
            raise ValueError("additional demo family comment is not synthetic")
        for member in row["sangats"]:
            _require_allowed_fields(
                member,
                {"sangat_key", "relationship"},
                f"synthetic family member {row['key']}",
            )
            if member["sangat_key"] not in sangat_keys or member["relationship"] != "SELF":
                raise ValueError("additional demo family references unknown synthetic Sangat")
    for row in payload["sevadars"]:
        _require_allowed_fields(
            row,
            {
                "key",
                "sangat_key",
                "simsv1_sevadar_id",
                "simsv1_card_id",
                "email",
                "birth_year",
                "status",
                "is_initiated",
                "current_occupation",
                "induction_completed",
                "qr_code",
            },
            f"synthetic Sevadar {row['key']}",
        )
        if row.get("sangat_key") not in sangat_keys or not str(row["key"]).startswith("synthetic-"):
            raise ValueError("additional demo Sevadar reference is not synthetic")
        if not str(row.get("current_occupation", "")).strip():
            raise ValueError("additional demo Sevadar occupation is empty")
        _assert_demo_email(row.get("email"), f"synthetic Sevadar {row['key']}")
        if row.get("qr_code") and not str(row["qr_code"]).startswith("DEMO-SYNTHETIC-"):
            raise ValueError("additional demo QR code is not synthetic")


def _require_allowed_fields(row: dict[str, Any], allowed: set[str], label: str) -> None:
    unexpected = set(row) - allowed
    if unexpected:
        raise ValueError(f"{label} contains unexpected fields: {sorted(unexpected)}")


def _is_retired_skill_code(row: dict[str, Any]) -> bool:
    field_name = re.sub(r"[_\s]+", " ", str(row.get("field_name", "")).strip().casefold())
    return field_name in {"skill", "skill type"}


REMOVED_DEMO_CERTIFICATE_NAMES = frozenset({"third booster"})


def _is_removed_demo_certificate(row: dict[str, Any]) -> bool:
    name = str(row.get("name", "")).strip().casefold()
    return name in REMOVED_DEMO_CERTIFICATE_NAMES or "covid" in name


def _is_removed_demo_code(row: dict[str, Any]) -> bool:
    return any("covid" in str(value).casefold() for value in row.values())


def _validate_legacy_configuration_payload(payload: dict[str, Any]) -> None:
    provenance = payload.get("provenance", {})
    if provenance.get("source") != "legacy_django_configuration":
        raise ValueError("legacy configuration fixture has unexpected provenance")
    if provenance.get("contains_person_data") is not False:
        raise ValueError("legacy configuration fixture must contain no person data")
    if "skills" in payload or any(_is_retired_skill_code(row) for row in payload.get("codes", [])):
        raise ValueError("legacy skill configuration is retired")
    if any(_is_removed_demo_certificate(row) for row in payload.get("certificates", [])):
        raise ValueError("legacy configuration fixture contains a removed certificate")
    if any(_is_removed_demo_code(row) for row in payload.get("codes", [])):
        raise ValueError("legacy configuration fixture contains COVID configuration")
    forbidden_keys = {
        "email",
        "mobile",
        "first_name",
        "last_name",
        "person_id",
        "sangat_id",
        "sevadar_id",
        "photo",
    }

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if forbidden_keys.intersection(value):
                raise ValueError("legacy configuration fixture contains person fields")
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, str):
            normalised = re.sub(r"\s+", " ", value.strip().casefold())
            if "covid" in normalised or normalised == "third booster":
                raise ValueError("legacy configuration fixture contains removed COVID data")
            digits = re.sub(r"\D", "", value)
            if re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", value) or len(digits) >= 9:
                raise ValueError("legacy configuration fixture contains contact data")

    allowed_sections = {
        "codes": {
            "field_name",
            "field_value",
            "sequence",
            "effective_date",
            "effective_status",
            "long_description",
            "short_description",
        },
        "centres": {"code", "name", "type_code"},
        "certificates": {"add_to_seva_report", "id", "name", "requires_exp_dt", "requires_id"},
        "documents": {"doc_name", "id"},
        "seva_area_details": {
            "category_id",
            "event_type_id",
            "id",
            "seva_area_id",
            "seva_sub_area",
            "status_id",
        },
        "events": {"centre_code", "end_date", "id", "name", "start_date", "type_code"},
        "corrections": {"corrected_value", "event_id", "field", "original_value", "reason"},
    }
    for section, allowed in allowed_sections.items():
        for row in payload[section]:
            _require_allowed_fields(row, allowed, f"legacy {section}")

    walk(payload)
    for row in payload["events"]:
        if row.get("start_date") and row.get("end_date"):
            if row["end_date"] < row["start_date"]:
                raise ValueError(f"legacy event has invalid date range: {row['id']}")


def _fixture_key(row: dict[str, Any]) -> str:
    return str(row["key"])


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    return date.fromisoformat(value)


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _set_audit(record: AuditBase) -> None:
    record.created_at = FIXTURE_CREATED_AT
    record.updated_at = FIXTURE_CREATED_AT


def _assert_demo_email(value: str | None, label: str) -> None:
    if value is None or value.endswith(".invalid"):
        return
    raise ValueError(f"{label} must use .invalid email")


def _assert_demo_phone(value: str | None, label: str) -> None:
    if value is None:
        return
    digits = "".join(character for character in value if character.isdigit())
    if _is_reserved_demo_phone(digits, RESERVED_PHONE_E164_PREFIX, 11):
        return
    if _is_reserved_demo_phone(digits, RESERVED_PHONE_LOCAL_PREFIX, 10):
        return
    raise ValueError(f"{label} must use reserved phone range")


def _is_reserved_demo_phone(digits: str, prefix: str, length: int) -> bool:
    if len(digits) != length or not digits.startswith(prefix):
        return False
    suffix = int(digits[-3:])
    return RESERVED_PHONE_MIN_SUFFIX <= suffix <= RESERVED_PHONE_MAX_SUFFIX


def _section_keys(payload: dict[str, Any], section: str) -> set[str]:
    seen: set[str] = set()
    for row in payload.get(section, []):
        key = _fixture_key(row)
        if key in seen:
            raise ValueError(f"duplicate fixture key in {section}: {key}")
        seen.add(key)
    return seen


def _require_key(keys: set[str], key: str | None, label: str) -> None:
    if key is None or key in keys:
        return
    raise ValueError(f"unknown fixture reference for {label}: {key}")


def _expected_operational_counts(payload: dict[str, Any]) -> dict[str, int]:
    event_type_rows = [
        row for row in payload.get("event_types", []) if "legacy_event_type_code" not in row
    ]
    seva_area_rows = [
        row
        for row in payload.get("seva_areas", [])
        if "legacy_category_code" not in row and "legacy_detail_id" not in row
    ]
    # Decision 030: each depth-1 area gains a same-named default leaf.
    default_leaves = sum(1 for row in seva_area_rows if row.get("parent_key"))
    return {
        "event": len(payload.get("events", [])),
        "event_type": len(event_type_rows),
        "family": len(payload.get("families", [])),
        "family_sangat": sum(len(row.get("sangats", [])) for row in payload.get("families", [])),
        "sangat": len(payload.get("sangats", [])),
        "sangat_address": len(payload.get("sangats", [])),
        "rotation_cycle": len(payload.get("rotation_cycles", [])),
        "rotation_proposal": len(payload.get("rotation_proposals", [])),
        "seva": len(payload.get("seva_assignments", [])),
        "seva_area": len(seva_area_rows) + default_leaves,
        "sevadar": len(payload.get("sevadars", [])),
        "waitlist_contact_attempt": len(payload.get("waitlist_contact_attempts", [])),
        "waitlist_entry": len(payload.get("waitlist_entries", [])),
        "waitlist_type": len(payload.get("waitlist_types", [])),
    }


def validate_operational_fixture_payload(payload: dict[str, Any]) -> None:
    provenance = payload.get("provenance", {})
    if provenance.get("source") != "synthetic" or provenance.get("production_data") is not False:
        raise ValueError(
            "operational fixture provenance must be synthetic and production_data=false"
        )

    centres = _read_fixture(FIXTURE_ROOT / "reference" / "centres.json")
    users = _read_fixture(FIXTURE_ROOT / "demo" / "users.json")
    centre_codes = {str(row["code"]) for row in centres["centres"]}
    user_keys = _section_keys(users, "users")
    for row in users["users"]:
        for centre_code in _demo_user_centre_codes(row):
            _require_key(centre_codes, centre_code, f"user {row['key']}")
    sangat_keys = _section_keys(payload, "sangats")
    _section_keys(payload, "families")
    event_type_keys = _section_keys(payload, "event_types")
    seva_area_keys = _section_keys(payload, "seva_areas")
    event_keys = _section_keys(payload, "events")
    sevadar_keys = _section_keys(payload, "sevadars")
    waitlist_type_keys = _section_keys(payload, "waitlist_types")
    waitlist_entry_keys = _section_keys(payload, "waitlist_entries")
    rotation_cycle_keys = _section_keys(payload, "rotation_cycles")
    _section_keys(payload, "seva_assignments")
    _section_keys(payload, "waitlist_contact_attempts")
    _section_keys(payload, "rotation_proposals")

    for row in payload.get("sangats", []):
        label = f"sangat {row['key']}"
        _require_key(centre_codes, row.get("centre_code"), label)
        _assert_demo_email(row.get("email"), label)
        _assert_demo_phone(row.get("mobile"), label)
        _assert_demo_phone(row.get("alt_phone"), label)
    for row in payload.get("families", []):
        _require_key(centre_codes, row.get("centre_code"), f"family {row['key']}")
        for sangat in row.get("sangats", []):
            _require_key(sangat_keys, sangat.get("sangat_key"), f"family {row['key']}")
    for row in payload.get("seva_areas", []):
        _require_key(event_type_keys, row.get("event_type_key"), f"seva area {row['key']}")
        _require_key(seva_area_keys, row.get("parent_key"), f"seva area {row['key']}")
    for row in payload.get("events", []):
        _require_key(centre_codes, row.get("centre_code"), f"event {row['key']}")
        _require_key(event_type_keys, row.get("event_type_key"), f"event {row['key']}")
    for row in payload.get("sevadars", []):
        label = f"sevadar {row['key']}"
        _require_key(sangat_keys, row.get("sangat_key"), label)
        if "availability" in row:
            raise ValueError(
                f"{label}: availability is retired (Decision 028 / Plan 24); "
                "remove weekday availability from fixture payloads"
            )
    linked_sangat_keys: set[str] = set()
    for row in payload.get("families", []):
        for sangat in row.get("sangats", []):
            key = sangat.get("sangat_key")
            if key in linked_sangat_keys:
                raise ValueError(f"sangat {key}: linked to more than one family")
            linked_sangat_keys.add(key)
    orphan_keys = sorted(sangat_keys - linked_sangat_keys)
    if orphan_keys:
        raise ValueError(
            "every sangat must belong to a family (Decision 031); orphans: "
            + ", ".join(orphan_keys)
        )
    for row in payload.get("seva_assignments", []):
        _require_key(sevadar_keys, row.get("sevadar_key"), f"seva {row['key']}")
        _require_key(event_keys, row.get("event_key"), f"seva {row['key']}")
        _require_key(seva_area_keys, row.get("seva_area_key"), f"seva {row['key']}")
    for row in payload.get("waitlist_entries", []):
        _require_key(centre_codes, row.get("centre_code"), f"waitlist entry {row['key']}")
        _require_key(sangat_keys, row.get("sangat_key"), f"waitlist entry {row['key']}")
        _require_key(
            waitlist_type_keys, row.get("waitlist_type_key"), f"waitlist entry {row['key']}"
        )
        _require_key(user_keys, row.get("assigned_caller_key"), f"waitlist entry {row['key']}")
    for row in payload.get("waitlist_contact_attempts", []):
        _require_key(
            waitlist_entry_keys,
            row.get("waitlist_entry_key"),
            f"waitlist contact attempt {row['key']}",
        )
        _require_key(
            user_keys,
            row.get("attempted_by_key"),
            f"waitlist contact attempt {row['key']}",
        )
    for row in payload.get("rotation_cycles", []):
        _require_key(centre_codes, row.get("centre_code"), f"rotation cycle {row['key']}")
        _require_key(seva_area_keys, row.get("category_area_key"), f"rotation cycle {row['key']}")
    for row in payload.get("rotation_proposals", []):
        _require_key(
            rotation_cycle_keys, row.get("rotation_cycle_key"), f"rotation proposal {row['key']}"
        )
        _require_key(sangat_keys, row.get("sangat_key"), f"rotation proposal {row['key']}")
        _require_key(seva_area_keys, row.get("current_seva_area_key"), f"rotation {row['key']}")
        _require_key(seva_area_keys, row.get("proposed_seva_area_key"), f"rotation {row['key']}")
        _require_key(waitlist_entry_keys, row.get("waitlist_entry_key"), f"rotation {row['key']}")

    expected_counts = payload.get("expected_counts", {})
    if expected_counts != _expected_operational_counts(payload):
        raise ValueError("operational fixture expected_counts do not match fixture rows")


def demo_expected_counts() -> dict[str, int]:
    centres = _read_fixture(FIXTURE_ROOT / "reference" / "centres.json")
    languages = _read_fixture(FIXTURE_ROOT / "reference" / "languages.json")
    suburbs = _read_fixture(FIXTURE_ROOT / "reference" / "suburbs.json")
    users = _read_fixture(FIXTURE_ROOT / "demo" / "users.json")
    operational = _read_demo_operational_fixture()
    validate_operational_fixture_payload(operational)
    return {
        "centres": len(centres["centres"]),
        "languages": len(languages["languages"]),
        "suburbs": len(suburbs["suburbs"]),
        "demo_users": len(users["users"]),
        "demo_user_roles": _demo_user_role_count(users),
        "identity_accounts": len(users["users"]),
        "local_credentials": len(users["users"]),
        **operational["expected_counts"],
    }


def _demo_user_centre_codes(row: dict[str, Any]) -> list[str | None]:
    centre_codes = row.get("centre_codes")
    if centre_codes is not None:
        return list(centre_codes)
    centre_code = row.get("centre_code")
    return [centre_code] if centre_code else [None]


def _demo_user_role_count(payload: dict[str, Any]) -> int:
    return sum(len(_demo_user_centre_codes(row)) for row in payload["users"])


def _legacy_status_active(value: Any) -> bool:
    return str(value).strip().upper() in {"1", "A", "ACTIVE", "ACTV", "TRUE"}


def _seed_legacy_catalogues(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
) -> None:
    for centre_code, centre_id in centre_ids.items():
        for row in payload["certificates"]:
            source_id = str(row["id"])
            certificate_id = fixture_id("legacy-certificate", f"{centre_code}:{source_id}")
            certificate_code = generate_certificate_type_code(
                session,
                str(row["name"]),
                centre_id,
                exclude_id=certificate_id,
            )
            certificate = session.get(CertificateType, certificate_id) or CertificateType(
                id=certificate_id,
                centre_id=centre_id,
                name=str(row["name"]),
                code=certificate_code,
            )
            certificate.centre_id = centre_id
            certificate.name = str(row["name"])
            certificate.code = certificate_code
            certificate.requires_id_number = bool(row.get("requires_id"))
            certificate.requires_expiry = bool(row.get("requires_exp_dt"))
            certificate.show_on_report = bool(row.get("add_to_seva_report"))
            certificate.is_active = True
            _set_audit(certificate)
            session.add(certificate)

        for row in payload["documents"]:
            source_id = str(row["id"])
            doc_name = str(row["doc_name"])
            document_id = fixture_id("legacy-document-type", f"{centre_code}:{source_id}")
            document_code = generate_document_type_code(
                session,
                doc_name,
                centre_id,
                exclude_id=document_id,
            )
            document = session.get(SevadarDocumentType, document_id) or SevadarDocumentType(
                id=document_id,
                centre_id=centre_id,
                name=doc_name,
                code=document_code,
            )
            document.centre_id = centre_id
            document.name = doc_name
            document.code = document_code
            document.is_required = False
            document.allows_multiple = False
            document.requires_expiry = False
            document.is_active = True
            _set_audit(document)
            session.add(document)


def _seed_legacy_event_types_and_areas(
    session: Session,
    payload: dict[str, Any],
) -> dict[str, str]:
    event_type_names = {
        str(row["field_value"]): (row.get("long_description") or row.get("short_description"))
        for row in payload["codes"]
        if row.get("field_name") == "Event Type"
    }
    type_codes = {str(row["type_code"]) for row in payload["events"] if row.get("type_code")}
    type_codes.update(
        str(row["event_type_id"])
        for row in payload["seva_area_details"]
        if row.get("event_type_id")
    )
    parent_centre = session.exec(
        select(Centre)
        .where(Centre.hierarchy_role == CentreHierarchyRole.PARENT)
        .order_by(Centre.id)
    ).first()
    if parent_centre is None:
        raise RuntimeError("reference fixture requires a Satsang parent centre")
    catalogue_owner_id = parent_centre.id
    event_type_ids: dict[str, str] = {}
    event_type_codes: dict[str, str] = {}
    for source_code in sorted(type_codes):
        event_type_id = fixture_id("legacy-event-type", source_code)
        event_type_name = (event_type_names.get(source_code) or "Event type").strip()
        event_type = session.get(EventType, event_type_id) or EventType(id=event_type_id)
        event_type.code = generate_event_type_code(
            session,
            event_type_name,
            exclude_id=event_type_id,
        )
        event_type.name = event_type_name
        event_type.is_active = True
        _set_audit(event_type)
        session.add(event_type)
        session.flush()
        event_type_ids[source_code] = event_type_id
        event_type_codes[source_code] = event_type.code

    category_names = {
        str(row["field_value"]): (row.get("long_description") or row.get("short_description"))
        for row in payload["codes"]
        if row.get("field_name") == "Seva Category"
    }
    area_names = {
        str(row["field_value"]): (row.get("long_description") or row.get("short_description"))
        for row in payload["codes"]
        if row.get("field_name") == "Seva Area"
    }
    category_ids: dict[tuple[str, str], str] = {}
    area_ids: dict[tuple[str, str, str], str] = {}
    for row in payload["seva_area_details"]:
        category_source = str(row["category_id"])
        area_source = str(row["seva_area_id"])
        event_type_source = str(row["event_type_id"])
        category_key = (event_type_source, category_source)
        category_id = category_ids.get(category_key)
        if category_id is None:
            category_id = fixture_id(
                "legacy-seva-category",
                f"{event_type_source}:{category_source}",
            )
            category_name = (category_names.get(category_source) or "Unlabelled category").strip()
            category = session.get(SevaArea, category_id) or SevaArea(
                id=category_id,
                parent_centre_id=catalogue_owner_id,
                event_type_id=event_type_ids[event_type_source],
                name=category_name,
                code="pending",
                depth=0,
            )
            category.parent_centre_id = catalogue_owner_id
            category.event_type_id = event_type_ids[event_type_source]
            category.name = category_name
            category.code = generate_seva_area_code(
                session,
                category_name,
                event_type_codes[event_type_source],
                catalogue_owner_id,
                exclude_id=category_id,
            )
            category.depth = 0
            category.is_active = True
            _set_audit(category)
            session.add(category)
            session.flush()
            category_ids[category_key] = category_id

        category = session.get(SevaArea, category_id)
        if category is None:
            raise RuntimeError(f"unknown legacy seva category: {category_id}")
        area_key = (event_type_source, category_source, area_source)
        if area_key in area_ids:
            continue
        area_id = fixture_id(
            "legacy-seva-area",
            f"{event_type_source}:{category_source}:{area_source}",
        )
        area_name = (area_names.get(area_source) or "Unlabelled area").strip()
        area = session.get(SevaArea, area_id) or SevaArea(
            id=area_id,
            parent_centre_id=catalogue_owner_id,
            parent_id=category_id,
            event_type_id=event_type_ids[event_type_source],
            name=area_name,
            code="pending",
            depth=1,
        )
        area.parent_centre_id = catalogue_owner_id
        area.parent_id = category_id
        area.event_type_id = event_type_ids[event_type_source]
        area.name = area_name
        area.code = generate_seva_area_code(
            session,
            area_name,
            category.code,
            catalogue_owner_id,
            exclude_id=area_id,
        )
        area.depth = 1
        area.is_active = True
        _set_audit(area)
        session.add(area)
        session.flush()
        area_ids[area_key] = area_id

    for row in payload["seva_area_details"]:
        category_source = str(row["category_id"])
        area_source = str(row["seva_area_id"])
        event_type_source = str(row["event_type_id"])
        source_id = str(row["id"])
        sub_area_id = fixture_id("legacy-seva-sub-area", source_id)
        area = session.get(SevaArea, area_ids[(event_type_source, category_source, area_source)])
        if area is None:
            raise RuntimeError(f"unknown legacy seva-area reference: {source_id}")
        sub_area_name = str(row["seva_sub_area"]).strip() or "Unlabelled sub-area"
        sub_area = session.get(SevaArea, sub_area_id) or SevaArea(
            id=sub_area_id,
            parent_centre_id=catalogue_owner_id,
            parent_id=area.id,
            event_type_id=event_type_ids[event_type_source],
            name=sub_area_name,
            code="pending",
            depth=2,
        )
        sub_area.parent_centre_id = catalogue_owner_id
        sub_area.parent_id = area.id
        sub_area.event_type_id = event_type_ids[event_type_source]
        sub_area.name = sub_area_name
        sub_area.code = generate_seva_area_code(
            session,
            sub_area_name,
            area.code,
            catalogue_owner_id,
            exclude_id=sub_area_id,
        )
        sub_area.depth = 2
        sub_area.is_active = _legacy_status_active(row.get("status_id"))
        _set_audit(sub_area)
        session.add(sub_area)
        session.flush()

    from app.services.catalogue_scope import clone_parent_catalogue

    for target in session.exec(
        select(Centre).where(
            Centre.hierarchy_role == CentreHierarchyRole.PARENT,
            Centre.id != catalogue_owner_id,
        )
    ).all():
        clone_parent_catalogue(session, catalogue_owner_id, target.id, FIXTURE_MARKER)
    session.flush()
    return event_type_ids


def _seed_legacy_events(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    event_type_ids: dict[str, str],
) -> None:
    for row in payload["events"]:
        centre_code = str(row["centre_code"])
        type_code = str(row["type_code"])
        start_date = _parse_date(row.get("start_date"))
        end_date = _parse_date(row.get("end_date"))
        key = f"source:{row['id']}"
        event_id = fixture_id("legacy-event", key)
        event = session.get(Event, event_id) or Event(
            id=event_id,
            centre_id=centre_ids[centre_code],
            event_type_id=event_type_ids[type_code],
            name=str(row["name"]),
        )
        event.centre_id = centre_ids[centre_code]
        event.event_type_id = event_type_ids[type_code]
        event.name = str(row["name"])
        event.start_date = start_date
        event.end_date = end_date
        event_year = re.search(r"\b(?:19|20)\d{2}\b", event.name)
        event.is_active = (
            end_date is None
            and (event_year is None or int(event_year.group()) >= FIXTURE_CREATED_AT.year)
        ) or (end_date is not None and end_date >= FIXTURE_CREATED_AT.date())
        event.notes = "Imported non-person configuration from legacy Django."
        _set_audit(event)
        session.add(event)


def _seed_legacy_configuration(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
) -> None:
    _seed_legacy_catalogues(session, payload, centre_ids)
    event_type_ids = _seed_legacy_event_types_and_areas(session, payload)
    _seed_legacy_events(session, payload, centre_ids, event_type_ids)
    session.flush()


def _assert_fixture_seed_allowed(session: Session) -> None:
    if settings.APP_ENV == "production":
        raise RuntimeError("fixture seed is not allowed in production")
    bind = session.get_bind()
    if bind.dialect.name != "sqlite":
        raise RuntimeError("fixture seed requires disposable SQLite")
    database = getattr(bind.url, "database", None)
    if not database:
        return
    raw_path = Path(database).expanduser()
    if raw_path.is_symlink() or raw_path.parent.is_symlink():
        raise RuntimeError("fixture seed refuses symlinked database paths")
    path = raw_path.resolve()
    if path.name in {"db.sqlite3", "legacy_db.sqlite3", "sims.db"}:
        raise RuntimeError("fixture seed refuses source or unsafe SQLite database")
    approved_project_root = (Path.cwd() / ".local").resolve()
    approved_temp_roots = [Path(tempfile.gettempdir()).resolve()]
    runner_temp = os.getenv("RUNNER_TEMP")
    if runner_temp:
        approved_temp_roots.append(Path(runner_temp).expanduser().resolve())
    is_approved_temp = any(path.is_relative_to(root) for root in approved_temp_roots)
    approved_names = {"sims-dev.db", "test-sims.db", "sims-qa.db", "sims-e2e.db"}
    if path.name not in approved_names and not is_approved_temp:
        raise RuntimeError("fixture seed requires approved disposable SQLite database")
    if path.parent != approved_project_root and not is_approved_temp:
        raise RuntimeError("fixture seed requires approved disposable SQLite database")


def _merge_language_rows(
    session: Session,
    language: Language,
    duplicates: list[Language],
) -> None:
    for duplicate in duplicates:
        links = session.exec(
            select(SevadarLanguage).where(SevadarLanguage.language_id == duplicate.id)
        ).all()
        for link in links:
            existing_link = session.exec(
                select(SevadarLanguage).where(
                    (SevadarLanguage.sevadar_id == link.sevadar_id)
                    & (SevadarLanguage.language_id == language.id)
                )
            ).first()
            if existing_link is None:
                link.language_id = language.id
            else:
                session.delete(link)
        session.delete(duplicate)


def _seed_languages(session: Session) -> int:
    """Seed the shared language catalog used by sevadar language pickers."""
    payload = _read_fixture(FIXTURE_ROOT / "reference" / "languages.json")
    count = 0
    for row in payload["languages"]:
        code = str(row["code"]).strip().lower()
        name = str(row["name"]).strip()
        lang_id = fixture_id("language", code)
        existing = session.exec(
            select(Language)
            .where((Language.code == code) | (Language.name == name))
            .order_by(Language.id)
        ).all()
        language = next((item for item in existing if item.id == lang_id), None)
        if language is None and existing:
            language = existing[0]
        if language is None:
            language = Language(id=lang_id, code=code, name=name)
        else:
            _merge_language_rows(
                session,
                language,
                [item for item in existing if item.id != language.id],
            )
        language.code = code
        language.name = name
        language.is_active = True
        _set_audit(language)
        session.add(language)
        count += 1
    return count


def _seed_suburbs(session: Session) -> int:
    """Seed the state-scoped suburb catalogue behind the sangat address picker.

    A migrated deployment builds this list from the legacy ``configmgmt_address``
    table; the fixture only has to make a freshly seeded environment usable,
    because saving a new family requires a suburb.
    """
    payload = _read_fixture(FIXTURE_ROOT / "reference" / "suburbs.json")
    count = 0
    for row in payload["suburbs"]:
        name = str(row["name"]).strip()
        state = AustralianState(str(row["state"]).strip())
        postcode = str(row["postcode"]).strip()
        suburb_id = fixture_id("suburb", f"{state.value}:{name.lower()}")
        suburb = session.get(Suburb, suburb_id)
        if suburb is None:
            # An operator or legacy import may already own this pairing; the
            # table has no unique constraint, so match before inserting.
            suburb = session.exec(
                select(Suburb).where(
                    func.lower(Suburb.name) == name.lower(),
                    Suburb.state == state,
                )
            ).first()
        if suburb is None:
            suburb = Suburb(id=suburb_id)
        suburb.name = name
        suburb.state = state
        suburb.postcode = postcode
        _set_audit(suburb)
        session.add(suburb)
        count += 1
    return count


def seed_reference_data(session: Session) -> dict[str, int]:
    _assert_fixture_seed_allowed(session)
    legacy_configuration = _read_fixture(LEGACY_CONFIGURATION_FIXTURE)
    _validate_legacy_configuration_payload(legacy_configuration)
    seed_rbac(session.connection())
    payload = _read_fixture(FIXTURE_ROOT / "reference" / "centres.json")
    count = 0
    centre_rows = payload["centres"]
    satellite_parents = {
        "hobart-satellite": "melbourne",
        "launceston-satellite": "melbourne",
        "darwin-satellite": "sydney",
    }
    for row in centre_rows:
        centre_id = fixture_id("centre", row["key"])
        centre = session.get(Centre, centre_id) or Centre(id=centre_id)
        centre.name = row["name"]
        centre.code = row["code"]
        centre.state = AustralianState(row["state"])
        centre.classification = CentreClassification.SATSANG
        parent_key = satellite_parents.get(row["key"])
        centre.hierarchy_role = (
            CentreHierarchyRole.SATELLITE if parent_key else CentreHierarchyRole.PARENT
        )
        centre.parent_centre_id = fixture_id("centre", parent_key) if parent_key else None
        centre.street_address = row.get("street_address")
        centre.suburb = row.get("suburb")
        centre.postcode = row.get("postcode")
        centre.is_active = True
        centre.notes = row.get("notes")
        centre.created_at = FIXTURE_CREATED_AT
        centre.updated_at = FIXTURE_CREATED_AT
        session.add(centre)
        count += 1
    fixture_centre_ids = {
        str(row["code"]): fixture_id("centre", str(row["key"])) for row in payload["centres"]
    }
    _seed_legacy_configuration(session, legacy_configuration, fixture_centre_ids)
    language_count = _seed_languages(session)
    suburb_count = _seed_suburbs(session)
    session.commit()
    return {"centres": count, "languages": language_count, "suburbs": suburb_count}


def _centres_by_code(session: Session) -> dict[str, str]:
    return {centre.code: centre.id for centre in session.exec(select(Centre)).all()}


def _seed_demo_users(session: Session, payload: dict[str, Any]) -> dict[str, int]:
    centre_ids = _centres_by_code(session)
    user_count = 0
    assignment_count = 0
    for row in payload["users"]:
        _assert_demo_email(row.get("email"), f"user {row['key']}")
        user_id = fixture_id("user", row["key"])
        user = session.get(User, user_id) or User(id=user_id)
        user.username = row["username"]
        user.email = row.get("email")
        user.first_name = row["first_name"]
        user.last_name = row["last_name"]
        user.is_active = True
        user.created_at = FIXTURE_CREATED_AT
        user.updated_at = FIXTURE_CREATED_AT
        session.add(user)
        session.flush()
        _ensure_demo_local_identity(session, user, row["password"], row["key"])

        for index, centre_code in enumerate(_demo_user_centre_codes(row)):
            assignment_key = row["key"] if index == 0 else f"{row['key']}:{centre_code}"
            assignment_id = fixture_id("user-centre-role", assignment_key)
            assignment = session.get(UserCentreRole, assignment_id) or UserCentreRole(
                id=assignment_id,
                user_id=user.id,
                role_id=role_id(RoleEnum(row["role"])),
            )
            assignment.user_id = user.id
            assignment.role_id = role_id(RoleEnum(row["role"]))
            assignment.centre_id = centre_ids[centre_code] if centre_code else None
            assignment.expires_at = None
            assignment.granted_at = FIXTURE_CREATED_AT
            assignment.created_at = FIXTURE_CREATED_AT
            assignment.updated_at = FIXTURE_CREATED_AT
            session.add(assignment)
            assignment_count += 1
        user_count += 1
    return {
        "demo_users": user_count,
        "demo_user_roles": assignment_count,
        "identity_accounts": user_count,
        "local_credentials": user_count,
    }


def _fixture_password_parts(password: str, key: str) -> tuple[str, str, int]:
    salt = hashlib.sha256(f"sims-fixture-salt:{key}".encode()).digest()[:16]
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return (
        base64.b64encode(digest).decode(),
        base64.b64encode(salt).decode(),
        PASSWORD_ITERATIONS,
    )


def _ensure_demo_local_identity(session: Session, user: User, password: str, key: str) -> None:
    validate_password_policy(password, username=user.username)
    password_hash, password_salt, iterations = _fixture_password_parts(password, key)

    credential = session.exec(
        select(LocalCredential).where(LocalCredential.user_id == user.id)
    ).first()
    if credential is None:
        credential = LocalCredential(id=fixture_id("local-credential", key), user_id=user.id)
    credential.user_id = user.id
    credential.password_hash = password_hash
    credential.password_salt = password_salt
    credential.iterations = iterations
    credential.password_changed_at = FIXTURE_CREATED_AT
    _set_audit(credential)
    session.add(credential)

    subject = canonical_username(user.username)
    identity = session.exec(
        select(IdentityAccount).where(
            IdentityAccount.provider == "local",
            IdentityAccount.issuer == LOCAL_ISSUER,
            IdentityAccount.subject == subject,
        )
    ).first()
    if identity is None:
        identity = IdentityAccount(id=fixture_id("identity-account", key), user_id=user.id)
    identity.user_id = user.id
    identity.provider = "local"
    identity.issuer = LOCAL_ISSUER
    identity.subject = subject
    identity.email = canonical_email(user.email)
    identity.verified_at = FIXTURE_CREATED_AT
    _set_audit(identity)
    session.add(identity)


def _seed_sangats(
    session: Session, payload: dict[str, Any], centre_ids: dict[str, str]
) -> dict[str, str]:
    sangat_ids: dict[str, str] = {}
    for row in payload["sangats"]:
        sangat_id = sangat_fixture_id(row["key"])
        sangat = session.get(Sangat, sangat_id) or Sangat(
            id=sangat_id,
            centre_id=centre_ids[row["centre_code"]],
        )
        sangat.centre_id = centre_ids[row["centre_code"]]
        sangat.first_name = row["first_name"]
        sangat.last_name = row["last_name"]
        sangat.middle_name = row.get("middle_name")
        sangat.preferred_name = row.get("preferred_name")
        sangat.gender = GenderEnum(row["gender"])
        sangat.title = row.get("title")
        sangat.mobile = row.get("mobile")
        sangat.alt_phone = row.get("alt_phone")
        sangat.status = SangatStatus(row.get("status", SangatStatus.ACTIVE.value))
        sangat.contact_preference = ContactPreference(row["contact_preference"])
        sangat.comments = row.get("comments")
        _set_audit(sangat)
        session.add(sangat)

        address = row["address"]
        address_id = sangat_address_fixture_id(row["key"])
        sangat_address = session.get(SangatAddress, address_id) or SangatAddress(
            id=address_id,
            sangat_id=sangat.id,
        )
        sangat_address.sangat_id = sangat.id
        sangat_address.address_type = AddressType.HOME
        sangat_address.street_address = address.get("street_address")
        sangat_address.suburb = address.get("suburb")
        sangat_address.state = AustralianState(address["state"])
        sangat_address.postcode = address.get("postcode")
        sangat_address.country = address.get("country", "Australia")
        sangat_address.is_primary = True
        _set_audit(sangat_address)
        session.add(sangat_address)
        sangat_ids[row["key"]] = sangat_id
    session.flush()
    return sangat_ids


def _seed_families(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    sangat_ids: dict[str, str],
) -> dict[str, str]:
    family_ids: dict[str, str] = {}
    for row in payload["families"]:
        family_id = fixture_id("family", row["key"])
        family = session.get(Family, family_id) or Family(id=family_id)
        family.centre_id = centre_ids[row["centre_code"]]
        family.suburb = row.get("suburb")
        family.state = AustralianState(row["state"])
        family.postcode = row.get("postcode")
        family.comments = row.get("comments")
        _set_audit(family)
        session.add(family)
        family_ids[row["key"]] = family_id

        for sangat in row["sangats"]:
            link_key = f"{row['key']}:{sangat['sangat_key']}"
            link_id = family_sangat_fixture_id(link_key)
            family_sangat = session.get(FamilySangat, link_id)
            if family_sangat is None:
                # Migration-created links use random IDs; retain those rows and
                # move them to deterministic fixture family ownership.
                family_sangat = session.exec(
                    select(FamilySangat).where(
                        FamilySangat.sangat_id == sangat_ids[sangat["sangat_key"]]
                    )
                ).first()
            if family_sangat is None:
                family_sangat = FamilySangat(
                    id=link_id,
                    family_id=family.id,
                    sangat_id=sangat_ids[sangat["sangat_key"]],
                )
            family_sangat.family_id = family.id
            family_sangat.sangat_id = sangat_ids[sangat["sangat_key"]]
            family_sangat.relationship = sangat.get("relationship")
            _set_audit(family_sangat)
            session.add(family_sangat)
    session.flush()
    return family_ids


def _seed_event_types_and_areas(
    session: Session, payload: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    catalogue_owner = session.exec(
        select(Centre)
        .where(
            Centre.classification == CentreClassification.SATSANG,
            Centre.hierarchy_role == CentreHierarchyRole.PARENT,
        )
        .order_by(Centre.id)
    ).first()
    if catalogue_owner is None:
        raise RuntimeError("reference fixture requires a Satsang parent centre")
    catalogue_owner_id = catalogue_owner.id
    event_type_ids: dict[str, str] = {}
    event_type_codes: dict[str, str] = {}
    event_type_sources: dict[str, str] = {}
    for row in payload["event_types"]:
        legacy_code = row.get("legacy_event_type_code")
        if legacy_code:
            event_type_source = str(legacy_code)
            event_type_id = fixture_id("legacy-event-type", event_type_source)
            event_type = session.get(EventType, event_type_id)
            if event_type is None:
                raise RuntimeError(f"unknown legacy event type: {legacy_code}")
            event_type_sources[row["key"]] = event_type_source
        else:
            event_type_id = fixture_id("event-type", row["key"])
            event_type = session.get(EventType, event_type_id) or EventType(id=event_type_id)
            event_type.name = str(row["name"]).strip()
            event_type.code = generate_event_type_code(
                session,
                event_type.name,
                exclude_id=event_type_id,
            )
            event_type.is_active = True
            _set_audit(event_type)
            session.add(event_type)
            session.flush()
        event_type_ids[row["key"]] = event_type_id
        event_type_codes[row["key"]] = event_type.code

    area_ids: dict[str, str] = {}
    for row in payload["seva_areas"]:
        event_type_id = event_type_ids[row["event_type_key"]]
        legacy_category_code = row.get("legacy_category_code")
        legacy_detail_id = row.get("legacy_detail_id")
        if legacy_category_code:
            event_type_source = event_type_sources[row["event_type_key"]]
            area_id = fixture_id(
                "legacy-seva-category",
                f"{event_type_source}:{legacy_category_code}",
            )
            area = session.get(SevaArea, area_id)
        elif legacy_detail_id:
            area_id = fixture_id("legacy-seva-sub-area", str(legacy_detail_id))
            area = session.get(SevaArea, area_id)
        else:
            area_id = fixture_id("seva-area", row["key"])
            area = session.get(SevaArea, area_id) or SevaArea(
                id=area_id,
                parent_centre_id=catalogue_owner_id,
                event_type_id=event_type_id,
                name=str(row["name"]).strip(),
                code="pending",
            )
            parent_key = row.get("parent_key")
            parent = session.get(SevaArea, area_ids[parent_key]) if parent_key else None
            area.parent_centre_id = catalogue_owner_id
            area.parent_id = parent.id if parent else None
            area.event_type_id = event_type_id
            area.name = str(row["name"]).strip()
            area.code = generate_seva_area_code(
                session,
                area.name,
                parent.code if parent else event_type_codes[row["event_type_key"]],
                catalogue_owner_id,
                exclude_id=area_id,
            )
            area.depth = 1 if parent else 0
            area.is_active = True
            _set_audit(area)
            session.add(area)
            session.flush()
        if area is None or area.event_type_id != event_type_id:
            raise RuntimeError(f"unknown legacy seva-area reference: {row['key']}")
        area_ids[row["key"]] = area_id
    session.flush()
    # Decision 030: depth-1 areas get a same-named assignable leaf; remap keys so
    # seva / rotation fixtures attach to the leaf while category keys stay depth 0.
    from app.services.seva_area_taxonomy import ensure_default_leaf_for_area

    for row in payload["seva_areas"]:
        if "legacy_category_code" in row or "legacy_detail_id" in row:
            continue
        parent_key = row.get("parent_key")
        if not parent_key:
            continue
        area = session.get(SevaArea, area_ids[row["key"]])
        if area is None or area.depth != 1:
            continue
        leaf = ensure_default_leaf_for_area(session, area)
        if leaf is not None:
            area_ids[row["key"]] = leaf.id
    session.flush()
    return event_type_ids, area_ids


def _remove_obsolete_demo_taxonomy(session: Session) -> None:
    """Remove replaced synthetic taxonomy rows by their stable fixture IDs."""
    cycle = session.get(RotationCycle, fixture_id("rotation-cycle", "mel-community-2026"))
    if cycle is not None:
        session.delete(cycle)
        session.flush()

    root_id = fixture_id("seva-area", "community-seva")
    root = session.get(SevaArea, root_id)
    if root is not None:
        children = session.exec(select(SevaArea).where(SevaArea.parent_id == root.id)).all()
        child_ids = [child.id for child in children]
        grandchildren = (
            session.exec(select(SevaArea).where(SevaArea.parent_id.in_(child_ids))).all()
            if child_ids
            else []
        )
        for area in [*grandchildren, *children, root]:
            session.delete(area)
        session.flush()

    event_type = session.get(EventType, fixture_id("event-type", "weekly-satsang"))
    if event_type is not None:
        session.delete(event_type)
        session.flush()


def _temporary_remap_event_id(event_key: str) -> str:
    return fixture_id("event-remap", event_key)


def _remap_obsolete_demo_events(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    event_type_ids: dict[str, str],
    area_ids: dict[str, str],
) -> None:
    """Move old fixture sevas through valid REGULAR Seva event rows."""
    old_event_type_id = fixture_id("event-type", "weekly-satsang")
    if session.get(EventType, old_event_type_id) is None:
        return

    temporary_events: dict[str, str] = {}
    for row in payload["events"]:
        event_key = str(row["key"])
        temporary_id = _temporary_remap_event_id(event_key)
        event = session.get(Event, temporary_id) or Event(id=temporary_id)
        event.centre_id = centre_ids[row["centre_code"]]
        event.event_type_id = event_type_ids[row["event_type_key"]]
        event.name = row["name"]
        event.start_date = _parse_date(row.get("start_date"))
        event.end_date = _parse_date(row.get("end_date"))
        event.is_active = True
        event.notes = row.get("notes")
        _set_audit(event)
        session.add(event)
        temporary_events[event_key] = temporary_id
    session.flush()

    for row in payload["seva_assignments"]:
        seva = session.get(Seva, fixture_id("seva", row["key"]))
        if seva is None:
            continue
        seva.event_id = temporary_events[row["event_key"]]
        seva.seva_area_id = area_ids[row["seva_area_key"]]
        _set_audit(seva)
        session.add(seva)
    session.flush()

    for row in payload["events"]:
        old_event = session.get(Event, fixture_id("event", row["key"]))
        if old_event is not None:
            session.delete(old_event)
    session.flush()


def _remove_temporary_remap_events(session: Session, payload: dict[str, Any]) -> None:
    for row in payload["events"]:
        event = session.get(Event, _temporary_remap_event_id(str(row["key"])))
        if event is not None:
            session.delete(event)
    session.flush()


def _seed_events(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    event_type_ids: dict[str, str],
) -> dict[str, str]:
    event_ids: dict[str, str] = {}
    for row in payload["events"]:
        event_id = fixture_id("event", row["key"])
        event = session.get(Event, event_id) or Event(
            id=event_id,
            centre_id=centre_ids[row["centre_code"]],
            event_type_id=event_type_ids[row["event_type_key"]],
            name=row["name"],
        )
        event.centre_id = centre_ids[row["centre_code"]]
        event.event_type_id = event_type_ids[row["event_type_key"]]
        event.name = row["name"]
        event.start_date = _parse_date(row.get("start_date"))
        event.end_date = _parse_date(row.get("end_date"))
        event.is_active = True
        event.notes = row.get("notes")
        _set_audit(event)
        session.add(event)
        event_ids[row["key"]] = event_id
    session.flush()
    return event_ids


def _seed_sevadars(
    session: Session, payload: dict[str, Any], sangat_ids: dict[str, str]
) -> dict[str, str]:
    sevadar_ids: dict[str, str] = {}
    for row in payload["sevadars"]:
        sevadar_id = fixture_id("sevadar", row["key"])
        sevadar = session.get(Sevadar, sevadar_id) or Sevadar(
            id=sevadar_id,
            sangat_id=sangat_ids[row["sangat_key"]],
        )
        sevadar.sangat_id = sangat_ids[row["sangat_key"]]
        centre_id = session.exec(
            select(Sangat.centre_id).where(Sangat.id == sevadar.sangat_id)
        ).one()
        centre_state = session.exec(select(Centre.state).where(Centre.id == centre_id)).one()
        sevadar.simsv1_sevadar_id = row.get("simsv1_sevadar_id")
        sevadar.simsv1_card_id = row.get("simsv1_card_id") or format_simsv1_card_id(
            centre_state,
            sevadar.simsv1_sevadar_id,
        )
        sevadar.email = row.get("email")
        sevadar.status = SevadarStatus(row["status"])
        sevadar.birth_year = row.get("birth_year")
        sevadar.is_initiated = row.get("is_initiated", False)
        sevadar.current_occupation = row.get("current_occupation")
        sevadar.induction_completed = row.get("induction_completed", False)
        sevadar.induction_completed_at = _parse_date(row.get("induction_completed_at"))
        sevadar.general_comments = row.get("general_comments")
        sevadar.seva_continuous_start_date = _parse_date(row.get("seva_continuous_start_date"))
        _set_audit(sevadar)
        session.add(sevadar)
        sevadar_ids[row["key"]] = sevadar_id
        raw_qr_code = row.get("qr_code")
        if raw_qr_code:
            centre_id = session.exec(
                select(Sangat.centre_id).where(Sangat.id == sevadar.sangat_id)
            ).one()
            credential_id = fixture_id("qr-credential", row["key"])
            for existing in session.exec(
                select(QrCredential).where(
                    QrCredential.sevadar_id == sevadar.id,
                    QrCredential.id != credential_id,
                    QrCredential.status == QrCredentialStatus.ACTIVE,
                )
            ).all():
                existing.status = QrCredentialStatus.REVOKED
                existing.revoked_at = FIXTURE_CREATED_AT.replace(tzinfo=UTC)
                existing.revocation_reason = QrCredentialRevocationReason.FIXTURE_RESET
                existing.active_key = None
                session.add(existing)
            credential = session.get(QrCredential, credential_id) or QrCredential(
                id=credential_id,
                sevadar_id=sevadar.id,
                centre_id=centre_id,
            )
            credential.sevadar_id = sevadar.id
            credential.centre_id = centre_id
            credential.token_digest = raw_qr_code
            credential.kind = QrCredentialKind.LEGACY
            credential.status = QrCredentialStatus.ACTIVE
            credential.active_key = None
            credential.issued_at = FIXTURE_CREATED_AT.replace(tzinfo=UTC)
            credential.expires_at = None
            credential.revoked_at = None
            credential.replacement_for_id = None
            credential.revocation_reason = None
            _set_audit(credential)
            session.add(credential)
            session.flush()
            card_number = legacy_card_number(raw_qr_code)
            create_external_alias(
                session,
                source_system="fixture",
                namespace="qr",
                identifier_type=(
                    IdentifierType.CARD_NUMBER
                    if card_number is not None
                    else IdentifierType.CARD_CODE_DIGEST
                ),
                entity_type="sevadar",
                external_id=card_number or raw_qr_code,
                site_scope=centre_id,
                entity_uuid=sevadar.id,
                valid_from=FIXTURE_CREATED_AT.replace(tzinfo=UTC),
                source_row=row["key"],
                migration_run=FIXTURE_SEED_VERSION,
                provenance={"source": "demo_fixture"},
            )
        else:
            for existing in session.exec(
                select(QrCredential).where(
                    QrCredential.sevadar_id == sevadar.id,
                    QrCredential.status == QrCredentialStatus.ACTIVE,
                )
            ).all():
                existing.status = QrCredentialStatus.REVOKED
                existing.revoked_at = FIXTURE_CREATED_AT.replace(tzinfo=UTC)
                existing.revocation_reason = QrCredentialRevocationReason.FIXTURE_RESET
                existing.active_key = None
                session.add(existing)

    session.flush()
    return sevadar_ids


def _seed_seva_assignments(
    session: Session,
    payload: dict[str, Any],
    sevadar_ids: dict[str, str],
    event_ids: dict[str, str],
    area_ids: dict[str, str],
) -> dict[str, str]:
    seva_ids: dict[str, str] = {}
    for row in payload["seva_assignments"]:
        seva_id = fixture_id("seva", row["key"])
        seva = session.get(Seva, seva_id) or Seva(
            id=seva_id,
            sevadar_id=sevadar_ids[row["sevadar_key"]],
            event_id=event_ids[row["event_key"]],
            seva_area_id=area_ids[row["seva_area_key"]],
        )
        seva.sevadar_id = sevadar_ids[row["sevadar_key"]]
        seva.event_id = event_ids[row["event_key"]]
        seva.seva_area_id = area_ids[row["seva_area_key"]]
        seva.role = SevaRole(row["role"])
        seva.status = SevaStatus(row.get("status", SevaStatus.ACTIVE.value))
        seva.start_date = _parse_date(row.get("start_date"))
        seva.end_date = _parse_date(row.get("end_date"))
        seva.comments = row.get("comments")
        _set_audit(seva)
        session.add(seva)
        seva_ids[row["key"]] = seva_id
    session.flush()
    return seva_ids


def _seed_waitlist(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    sangat_ids: dict[str, str],
) -> dict[str, str]:
    waitlist_type_ids: dict[str, str] = {}
    for row in payload["waitlist_types"]:
        waitlist_type_id = fixture_id("waitlist-type", row["key"])
        waitlist_type = session.get(WaitlistType, waitlist_type_id) or WaitlistType(
            id=waitlist_type_id
        )
        waitlist_type.code = row["code"]
        waitlist_type.name = row["name"]
        waitlist_type.centre_id = centre_ids[row["centre_code"]] if row.get("centre_code") else None
        _set_audit(waitlist_type)
        session.add(waitlist_type)
        waitlist_type_ids[row["key"]] = waitlist_type_id

    waitlist_entry_ids: dict[str, str] = {}
    for row in payload["waitlist_entries"]:
        entry_id = fixture_id("waitlist-entry", row["key"])
        entry = session.get(WaitlistEntry, entry_id) or WaitlistEntry(
            id=entry_id,
            sangat_id=sangat_ids[row["sangat_key"]],
            waitlist_type_id=waitlist_type_ids[row["waitlist_type_key"]],
            centre_id=centre_ids[row["centre_code"]],
            original_waitlisted_at=_parse_date(row["original_waitlisted_at"]),
        )
        entry.sangat_id = sangat_ids[row["sangat_key"]]
        entry.waitlist_type_id = waitlist_type_ids[row["waitlist_type_key"]]
        entry.centre_id = centre_ids[row["centre_code"]]
        entry.position = row["position"]
        entry.status = WaitlistStatus(row["status"])
        entry.assigned_caller_id = fixture_id("user", row["assigned_caller_key"])
        entry.can_reach_on_time = row.get("can_reach_on_time")
        entry.wednesday_available = row.get("wednesday_available")
        entry.transport_mode = TransportMode(row["transport_mode"])
        entry.has_family_dependent = row.get("has_family_dependent")
        entry.family_arrangement = row.get("family_arrangement")
        entry.planned_leave_6m = row.get("planned_leave_6m")
        entry.original_waitlisted_at = _parse_date(row["original_waitlisted_at"])
        entry.is_available = row.get("is_available")
        entry.notes = row.get("notes")
        _set_audit(entry)
        session.add(entry)
        waitlist_entry_ids[row["key"]] = entry_id

    for row in payload["waitlist_contact_attempts"]:
        attempt_id = fixture_id("waitlist-contact-attempt", row["key"])
        attempt = session.get(WaitlistContactAttempt, attempt_id) or WaitlistContactAttempt(
            id=attempt_id,
            waitlist_entry_id=waitlist_entry_ids[row["waitlist_entry_key"]],
            attempted_at=_parse_datetime(row["attempted_at"]),
            attempted_by=fixture_id("user", row["attempted_by_key"]),
        )
        attempt.waitlist_entry_id = waitlist_entry_ids[row["waitlist_entry_key"]]
        attempt.attempted_at = _parse_datetime(row["attempted_at"])
        attempt.attempted_by = fixture_id("user", row["attempted_by_key"])
        attempt.method = ContactMethod(row["method"])
        attempt.outcome = ContactOutcome(row["outcome"])
        attempt.notes = row.get("notes")
        _set_audit(attempt)
        session.add(attempt)
    session.flush()
    return waitlist_entry_ids


def _seed_rotation(
    session: Session,
    payload: dict[str, Any],
    centre_ids: dict[str, str],
    sangat_ids: dict[str, str],
    area_ids: dict[str, str],
    waitlist_entry_ids: dict[str, str],
) -> dict[str, str]:
    cycle_ids: dict[str, str] = {}
    for row in payload["rotation_cycles"]:
        cycle_id = fixture_id("rotation-cycle", row["key"])
        cycle = session.get(RotationCycle, cycle_id) or RotationCycle(
            id=cycle_id,
            centre_id=centre_ids[row["centre_code"]],
            category_area_id=area_ids[row["category_area_key"]],
            name=row["name"],
            cycle_year=row["cycle_year"],
        )
        cycle.centre_id = centre_ids[row["centre_code"]]
        cycle.category_area_id = area_ids[row["category_area_key"]]
        cycle.name = row["name"]
        cycle.cycle_year = row["cycle_year"]
        cycle.status = CycleStatus(row["status"])
        cycle.opens_at = _parse_date(row.get("opens_at"))
        cycle.target_close_at = _parse_date(row.get("target_close_at"))
        cycle.notes = row.get("notes")
        _set_audit(cycle)
        session.add(cycle)
        cycle_ids[row["key"]] = cycle_id

    proposal_ids: dict[str, str] = {}
    for row in payload["rotation_proposals"]:
        proposal_id = fixture_id("rotation-proposal", row["key"])
        proposal = session.get(RotationProposal, proposal_id) or RotationProposal(
            id=proposal_id,
            rotation_cycle_id=cycle_ids[row["rotation_cycle_key"]],
            sangat_id=sangat_ids[row["sangat_key"]],
        )
        proposal.rotation_cycle_id = cycle_ids[row["rotation_cycle_key"]]
        proposal.sangat_id = sangat_ids[row["sangat_key"]]
        proposal.current_seva_area_id = area_ids.get(row.get("current_seva_area_key"))
        proposal.current_seva_start_date = _parse_date(row.get("current_seva_start_date"))
        proposal.proposed_seva_area_id = area_ids.get(row.get("proposed_seva_area_key"))
        proposal.proposed_role = (
            SevaRole(row["proposed_role"]) if row.get("proposed_role") else None
        )
        proposal.action = ProposalAction(row["action"])
        proposal.from_waitlist = row.get("from_waitlist", False)
        proposal.waitlist_entry_id = waitlist_entry_ids.get(row.get("waitlist_entry_key"))
        proposal.status = ProposalStatus(row["status"])
        proposal.comments = row.get("comments")
        _set_audit(proposal)
        session.add(proposal)
        proposal_ids[row["key"]] = proposal_id
    session.flush()
    return proposal_ids


def _seed_operational_data(session: Session, payload: dict[str, Any]) -> dict[str, int]:
    validate_operational_fixture_payload(payload)
    centre_ids = _centres_by_code(session)
    sangat_ids = _seed_sangats(session, payload, centre_ids)
    _seed_families(session, payload, centre_ids, sangat_ids)
    event_type_ids, area_ids = _seed_event_types_and_areas(session, payload)
    _remap_obsolete_demo_events(session, payload, centre_ids, event_type_ids, area_ids)
    event_ids = _seed_events(session, payload, centre_ids, event_type_ids)
    sevadar_ids = _seed_sevadars(session, payload, sangat_ids)
    _seed_seva_assignments(session, payload, sevadar_ids, event_ids, area_ids)
    _remove_temporary_remap_events(session, payload)
    waitlist_entry_ids = _seed_waitlist(session, payload, centre_ids, sangat_ids)
    _seed_rotation(session, payload, centre_ids, sangat_ids, area_ids, waitlist_entry_ids)
    _remove_obsolete_demo_taxonomy(session)
    return dict(payload["expected_counts"])


def _mark_demo_fixture(session: Session) -> None:
    marker = session.exec(
        select(DevFixtureMarker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).first() or DevFixtureMarker(
        id=fixture_id("marker", FIXTURE_MARKER),
        marker=FIXTURE_MARKER,
    )
    marker.seed_version = FIXTURE_SEED_VERSION
    marker.created_at = FIXTURE_CREATED_AT
    session.add(marker)


def _configure_fixture_database_centre(session: Session) -> None:
    centre = session.exec(select(Centre).where(Centre.code == "MEL")).one()
    setting = session.exec(select(DatabaseCentre)).first()
    if setting is not None:
        if setting.centre_id != centre.id:
            raise RuntimeError("demo fixture database centre is not Melbourne")
        return
    session.add(DatabaseCentre(centre_id=centre.id))
    session.flush()


def _assign_fixture_card_ids(session: Session) -> None:
    sevadars = session.exec(
        select(Sevadar).where(col(Sevadar.card_id).is_(None)).limit(10000)
    ).all()
    for sevadar in sevadars:
        assign_card_id(session, sevadar=sevadar)
    session.flush()


def _create_fixture_cards(session: Session) -> None:
    has_card = select(IdCard.id).where(IdCard.sevadar_id == Sevadar.id).exists()
    rows = session.exec(
        select(Sevadar, Sangat.centre_id)
        .join(Sangat, col(Sangat.id) == col(Sevadar.sangat_id))
        .where(col(Sevadar.card_id).is_not(None), ~has_card)
        .order_by(col(Sevadar.id))
        .limit(10000)
    ).all()
    for sevadar, centre_id in rows:
        create_initial_card(
            session,
            sevadar=sevadar,
            centre_id=centre_id,
            actor_id="fixture",
            source=IdCardEventSource.SYSTEM,
        )
    session.flush()


def seed_demo_data(session: Session) -> dict[str, int]:
    _assert_fixture_seed_allowed(session)
    operational = _read_demo_operational_fixture()
    counts = seed_reference_data(session)
    users = _read_fixture(FIXTURE_ROOT / "demo" / "users.json")
    counts.update(_seed_demo_users(session, users))
    counts.update(_seed_operational_data(session, operational))
    _mark_demo_fixture(session)
    _configure_fixture_database_centre(session)
    ensure_human_references(session, writer_id="fixture")
    _assign_fixture_card_ids(session)
    _create_fixture_cards(session)
    session.commit()
    return counts


def demo_fixture_present(session: Session) -> bool:
    bind = session.get_bind()
    if not inspect(bind).has_table("dev_fixture_marker"):
        return False
    marker = session.exec(
        select(DevFixtureMarker.marker).where(DevFixtureMarker.marker == FIXTURE_MARKER)
    ).first()
    return marker is not None


def assert_no_demo_dataset_in_production() -> None:
    if settings.APP_ENV != "production":
        return
    with Session(engine) as session:
        if demo_fixture_present(session):
            raise RuntimeError("demo fixture marker present in production database")
