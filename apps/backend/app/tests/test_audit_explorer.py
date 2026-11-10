"""Plan 10 Package 4 — audit explorer list/export coverage."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pytest
from sqlmodel import Session, select

from app.api.routes.audit import _stable_snapshot_at
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.identifier_alias import IdentifierType
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.audit_explorer import (
    AuditQueryFilters,
    _database_snapshot_at,
    entity_id_for_reference,
    export_audit_evidence,
    is_investigative_list,
)
from app.services.audit_service import record_registered
from app.services.identifiers import create_external_alias
from app.services.local_auth import ensure_local_credential
from app.tests.export_assertions import assert_no_iso_stamp_in_header_rows

API = "/api/v1"
PASSWORD = "valid passphrase 123"
pytestmark = [pytest.mark.integration, pytest.mark.regression]


@pytest.fixture
def session(migrated_session: Session) -> Session:
    return migrated_session


@pytest.fixture
def client(migrated_client):
    return migrated_client


def _make_user(session: Session, username: str) -> User:
    user = User(username=username.strip().casefold())
    session.add(user)
    session.flush()
    ensure_local_credential(session, user, PASSWORD)
    session.commit()
    session.refresh(user)
    return user


def _add_actor(session: Session, actor_id: str = "actor-1") -> None:
    session.add(User(id=actor_id, username=actor_id))
    session.flush()


def _assign(session: Session, user: User, role: Role) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    session.commit()


def _login(client, username: str) -> str:
    resp = client.post(f"{API}/auth/login", json={"username": username, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return resp.json()["csrf_token"]


def test_is_investigative_list_selective() -> None:
    assert is_investigative_list(AuditQueryFilters()) is False
    assert is_investigative_list(AuditQueryFilters(entity_type="user")) is False
    assert is_investigative_list(AuditQueryFilters(entity_id="abc")) is True
    assert is_investigative_list(AuditQueryFilters(entity_reference="SGT-MEL-000001")) is True
    assert is_investigative_list(AuditQueryFilters(correlation_id="r1")) is True


def test_audit_snapshot_uses_completed_database_second() -> None:
    now = datetime(2026, 8, 6, 12, 0, 5, 900_000, tzinfo=UTC)
    expected = datetime(2026, 8, 6, 12, 0, 4, tzinfo=UTC)

    assert _stable_snapshot_at(None, now, second_precision=True) == expected
    assert _stable_snapshot_at(now, now, second_precision=True) == expected
    assert _stable_snapshot_at(expected, now, second_precision=True) == expected
    assert _stable_snapshot_at(None, now, second_precision=False) == now


def test_export_snapshot_matches_manifest_generation_time(session: Session) -> None:
    generated_at = datetime(2026, 8, 6, 12, 0, 5, 900_000, tzinfo=UTC)

    assert _database_snapshot_at(session, generated_at) == generated_at


def test_list_filters_and_investigative_access_evidence(session: Session, client) -> None:
    centre = Centre(name="Explorer Centre", code="EXP", state="VIC")
    session.add(centre)
    session.commit()
    admin = _make_user(session, "audit.explorer.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)

    record_registered(
        session,
        action="user.password_reset",
        entity_type="user",
        entity_id="target-1",
        actor_id=admin.id,
        centre_id=centre.id,
        field="local_credential",
        new_value="reset",
        correlation_id="corr-1",
        reason="operator note with PII",
    )
    session.commit()

    csrf = _login(client, admin.username)

    browse = client.get(f"{API}/audit-log", headers={"X-CSRF-Token": csrf})
    assert browse.status_code == 200, browse.text
    assert browse.json()["total"] >= 1
    assert session.exec(select(AuditLog).where(AuditLog.action == "audit.log.list")).all() == []

    filtered = client.get(
        f"{API}/audit-log",
        params={"correlation_id": "corr-1", "event_class": "SECURITY_DECISION"},
        headers={"X-CSRF-Token": csrf},
    )
    assert filtered.status_code == 200, filtered.text
    body = filtered.json()
    assert body["total"] >= 1
    assert all(item["entity_type"] == "user" for item in body["items"])
    assert all(item["event_class"] == "SECURITY_DECISION" for item in body["items"])
    assert any(item.get("correlation_id") == "corr-1" for item in body["items"])
    assert all("entity_id" not in item and "centre_id" not in item for item in body["items"])
    item = next(row for row in body["items"] if row["action"] == "user.password_reset")
    assert item["new_value"] == "reset"
    assert item["reason"] == "operator note with PII"

    list_audits = session.exec(select(AuditLog).where(AuditLog.action == "audit.log.list")).all()
    assert len(list_audits) == 1
    assert list_audits[0].event_class == "ACCESS_ACTIVITY"


def test_list_returns_safe_entity_reference(session: Session, client) -> None:
    centre = Centre(name="Reference Centre", code="REF", state="VIC")
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Reference",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=42)
    session.add(sevadar)
    session.flush()
    create_external_alias(
        session,
        source_system="sims",
        namespace="SGT-REF",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sangat",
        external_id="SGT-REF-000001",
        site_scope=centre.id,
        entity_uuid=sangat.id,
    )
    admin = _make_user(session, "audit.reference.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    record_registered(
        session,
        action="sangat.update",
        entity_type="sangat",
        entity_id=sangat.id,
        actor_id=admin.id,
        centre_id=centre.id,
    )
    record_registered(
        session,
        action="sevadar.update",
        entity_type="sevadar",
        entity_id=sevadar.id,
        actor_id=admin.id,
        centre_id=centre.id,
    )
    session.commit()

    csrf = _login(client, admin.username)
    response = client.get(
        f"{API}/audit-log",
        params={"entity_type": "sangat"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200, response.text
    item = next(
        row for row in response.json()["items"] if row["entity_reference"] == "SGT-REF-000001"
    )
    assert item["entity_reference"] == "SGT-REF-000001"
    assert item["centre_reference"] == "Reference Centre"

    legacy_response = client.get(
        f"{API}/audit-log",
        params={"entity_type": "sevadar", "entity_reference": "#42"},
        headers={"X-CSRF-Token": csrf},
    )
    assert legacy_response.status_code == 200, legacy_response.text
    legacy_item = legacy_response.json()["items"][0]
    assert legacy_item["entity_reference"] == "#42 · Reference Kaur"
    assert sevadar.id not in legacy_response.text


def test_list_resolves_user_reference_and_hides_internal_ids(session: Session, client) -> None:
    centre = Centre(name="User Reference Centre", code="USR", state="VIC")
    session.add(centre)
    session.commit()
    admin = _make_user(session, "audit.target.user")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    record_registered(
        session,
        action="user.password_reset",
        entity_type="user",
        entity_id=admin.id,
        actor_id=admin.id,
        centre_id=centre.id,
    )
    record_registered(
        session,
        action="centre.create",
        entity_type="centre",
        entity_id=centre.id,
        actor_id=admin.id,
        centre_id=centre.id,
    )
    session.commit()
    assert (
        entity_id_for_reference(
            session,
            entity_type="centre",
            reference="User Reference Centre",
        )
        == centre.id
    )
    csrf = _login(client, admin.username)
    response = client.get(
        f"{API}/audit-log",
        params={"entity_type": "user", "entity_reference": admin.username},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200, response.text
    item = next(row for row in response.json()["items"] if row["action"] == "user.password_reset")
    assert item["entity_reference"] == admin.username
    assert item["centre_reference"] == "User Reference Centre"
    assert admin.id not in response.text

    centre_response = client.get(
        f"{API}/audit-log",
        params={"entity_type": "centre", "entity_reference": "User Reference Centre"},
        headers={"X-CSRF-Token": csrf},
    )
    assert centre_response.status_code == 200, centre_response.text
    centre_item = centre_response.json()["items"][0]
    assert centre_item["entity_reference"] == "User Reference Centre"
    assert centre.id not in centre_response.text


def test_centre_name_resolution_requires_unique_scoped_match(session: Session) -> None:
    first = Centre(name="Duplicate Public Name", code="DUP-A", state="VIC")
    second = Centre(name="Duplicate Public Name", code="DUP-B", state="VIC")
    outside = Centre(name="Outside Scope", code="OUTSIDE", state="VIC")
    session.add_all([first, second, outside])
    session.commit()

    assert (
        entity_id_for_reference(
            session,
            entity_type="centre",
            reference="Duplicate Public Name",
        )
        is None
    )
    assert (
        entity_id_for_reference(
            session,
            entity_type="centre",
            reference="Duplicate Public Name",
            scoped_centre_ids={second.id},
        )
        == second.id
    )
    assert (
        entity_id_for_reference(
            session,
            entity_type="centre",
            reference="Duplicate Public Name",
            scoped_centre_ids={outside.id},
        )
        is None
    )


def test_centre_code_wins_name_collision(session: Session) -> None:
    code_match = Centre(name="Code Match Centre", code="SHARED", state="VIC")
    name_match = Centre(name="SHARED", code="NAME-ONLY", state="VIC")
    session.add_all([code_match, name_match])
    session.commit()

    assert (
        entity_id_for_reference(session, entity_type="centre", reference="SHARED") == code_match.id
    )


def test_export_csv_json_checksum_and_access_evidence(session: Session, client) -> None:
    admin = _make_user(session, "audit.exporter")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-1",
        actor_id=admin.id,
        field="totp",
        new_value="confirmed",
    )
    session.commit()

    csrf = _login(client, admin.username)

    csv_resp = client.get(
        f"{API}/audit-log/export",
        params={"format": "csv", "action": "mfa.enrol"},
        headers={"X-CSRF-Token": csrf},
    )
    assert csv_resp.status_code == 200, csv_resp.text
    assert "text/csv" in csv_resp.headers["content-type"]
    checksum = csv_resp.headers["X-Checksum-SHA256"]
    assert checksum == hashlib.sha256(csv_resp.content).hexdigest()
    assert csv_resp.headers["X-Classification"] == "INTERNAL_AUDIT_EVIDENCE"
    assert "X-Generation-Id" not in csv_resp.headers
    manifest = json.loads(csv_resp.headers["X-Manifest"])
    assert "generation_id" not in csv_resp.content.decode()
    assert "generation_id" not in csv_resp.headers["X-Manifest"]

    assert manifest["checksum_sha256"] == checksum
    assert manifest["row_count"] >= 1
    assert b"mfa.enrol" in csv_resp.content
    assert b"# Rows matching the filters" in csv_resp.content
    assert b"# Cut off at the row limit" in csv_resp.content

    json_resp = client.get(
        f"{API}/audit-log/export",
        params={"format": "json", "action": "mfa.enrol"},
        headers={"X-CSRF-Token": csrf},
    )
    assert json_resp.status_code == 200, json_resp.text
    assert "application/json" in json_resp.headers["content-type"]
    assert json_resp.headers["X-Checksum-SHA256"] == hashlib.sha256(json_resp.content).hexdigest()
    payload = json_resp.json()
    assert "manifest" in payload and "items" in payload
    assert "generation_id" not in payload["manifest"]
    assert "generation_id" not in payload

    exports = session.exec(select(AuditLog).where(AuditLog.action == "audit.log.export")).all()
    assert len(exports) >= 2


def test_out_of_scope_centre_denial_does_not_use_invalid_foreign_key(
    session: Session, client
) -> None:
    centre = Centre(name="Scoped Explorer Centre", code="SCX", state="VIC")
    session.add(centre)
    session.commit()
    user = _make_user(session, "audit.scoped")
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    csrf = _login(client, user.username)

    response = client.get(
        f"{API}/audit-log",
        params={"centre_id": "missing-centre"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403
    repeated = client.get(
        f"{API}/audit-log",
        params={"centre_id": "missing-centre"},
        headers={"X-CSRF-Token": csrf},
    )
    assert repeated.status_code == 403
    denial = session.exec(
        select(AuditLog)
        .where(AuditLog.action == "audit.log.list.denied")
        .order_by(AuditLog.created_at.desc())
    ).first()
    assert denial is not None
    assert denial.centre_id is None
    assert (
        len(session.exec(select(AuditLog).where(AuditLog.action == "audit.log.list.denied")).all())
        == 1
    )


def test_export_service_bounds_and_redacts(session: Session) -> None:
    _add_actor(session)
    record_registered(
        session,
        action="user.password_reset",
        entity_type="user",
        entity_id="u-secret",
        actor_id="actor-1",
        field="password",
        old_value="plaintext-secret",
        new_value="also-secret",
    )
    session.commit()
    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id="u-secret"),
        scoped=None,
        export_format="csv",
        limit=10,
    )
    assert b"Hidden for security" in result.body
    assert b"plaintext-secret" not in result.body
    assert result.checksum_sha256 == hashlib.sha256(result.body).hexdigest()


def test_export_omits_internal_uuid_entity_references(session: Session) -> None:
    _add_actor(session)
    internal_id = "123e4567-e89b-12d3-a456-426614174000"
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id=internal_id,
        actor_id="actor-1",
        field="note",
        new_value=f"linked:{internal_id}",
        correlation_id=f"trace:{internal_id}",
        reason=f"reason:{internal_id}",
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id=internal_id),
        scoped=None,
        export_format="json",
        limit=10,
    )

    assert internal_id.encode() not in result.body
    assert b'"entity_id"' not in result.body
    assert b'"centre_id"' not in result.body


def test_export_uses_public_centre_names_and_unavailable_uuid_references(session: Session) -> None:
    _add_actor(session)
    centre = Centre(name="Public Centre Name", code="PCN", state="VIC")
    session.add(centre)
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None))
    session.flush()
    internal_id = "123e4567-e89b-12d3-a456-426614174000"
    record_registered(
        session,
        action="centre.update",
        entity_type="centre",
        entity_id=centre.id,
        actor_id="actor-1",
        centre_id=centre.id,
        correlation_id=f"trace:{internal_id}",
        field="reference",
        new_value=f"linked:{internal_id}",
    )
    record_registered(
        session,
        action="centre.update",
        entity_type="orphan",
        entity_id=internal_id,
        actor_id="actor-1",
        centre_id=None,
        correlation_id=internal_id,
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(),
        scoped=None,
        export_format="json",
        limit=10,
    )
    payload = json.loads(result.body)
    centre_item = next(item for item in payload["items"] if item["entity_type"] == "centre")
    orphan_item = next(item for item in payload["items"] if item["entity_type"] == "orphan")
    assert centre_item["entity_reference"] == "Public Centre Name"
    assert centre_item["centre_reference"] == "Public Centre Name"
    assert centre_item["correlation_id"] == "Reference unavailable"
    assert orphan_item["entity_reference"] == "Reference unavailable"
    assert orphan_item["correlation_id"] == "Reference unavailable"
    assert "Public Centre Name" in result.body.decode()
    assert "PCN" not in result.body.decode()
    assert internal_id not in result.body.decode()
    assert "generation_id" not in payload["manifest"]


def test_export_csv_neutralises_formula_cells(session: Session) -> None:
    _add_actor(session)
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-formula",
        actor_id="actor-1",
        field="note",
        new_value="=1+1",
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id="factor-formula"),
        scoped=None,
        export_format="csv",
        limit=10,
    )

    assert b"'=1+1" in result.body


def test_export_csv_neutralises_formula_cells_after_whitespace(session: Session) -> None:
    _add_actor(session)
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-formula-whitespace",
        actor_id="actor-1",
        field="note",
        new_value="\t =1+1",
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id="factor-formula-whitespace"),
        scoped=None,
        export_format="csv",
        limit=10,
    )

    assert b"'\t =1+1" in result.body


def test_id_card_reference_resolves_through_the_sevadar_card_id(session: Session) -> None:
    from app.tests.card_helpers import make_sevadar_with_card

    centre = Centre(name="Card Search Centre", code="CSC", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    sevadar, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=4242)
    session.commit()

    assert sevadar.card_id
    assert (
        entity_id_for_reference(
            session,
            entity_type="id_card",
            reference=sevadar.card_id,
            scoped_centre_ids={centre.id},
        )
        == card.id
    )
    assert (
        entity_id_for_reference(
            session, entity_type="id_card", reference=sevadar.card_id, scoped_centre_ids=set()
        )
        is None
    )


def test_id_card_reference_matches_every_card_row_of_the_sevadar(session: Session) -> None:
    from app.models.id_card import IdCard, IdCardStatus
    from app.services.audit_explorer import id_card_ids_for_reference
    from app.tests.card_helpers import make_sevadar_with_card

    centre = Centre(name="Two Card Centre", code="TCC", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    sevadar, first = make_sevadar_with_card(session, centre, simsv1_sevadar_id=5151)
    second = IdCard(
        centre_id=centre.id,
        sevadar_id=sevadar.id,
        status=IdCardStatus.PRINTED,
        issued_at=first.issued_at,
    )
    session.add(second)
    session.commit()
    assert sevadar.card_id

    found = id_card_ids_for_reference(
        session, reference=sevadar.card_id, scoped_centre_ids={centre.id}
    )

    assert set(found) == {first.id, second.id}
    assert (
        id_card_ids_for_reference(session, reference=sevadar.card_id, scoped_centre_ids=set()) == ()
    )


def test_export_csv_shows_local_times_readable_filters_and_keeps_json_iso(
    session: Session,
) -> None:
    import csv
    import io
    import re

    centre = Centre(name="Melbourne", code="MLX", state="VIC")
    session.add(centre)
    session.commit()
    session.add(DatabaseCentre(centre_id=centre.id))
    _add_actor(session)
    record_registered(
        session,
        action="mfa.enrol",
        entity_type="mfa_factor",
        entity_id="factor-local",
        actor_id="actor-1",
        field="expires_at",
        new_value="2026-03-15T09:00:00+00:00",
    )
    session.commit()
    filters = AuditQueryFilters(entity_id="factor-local")

    result = export_audit_evidence(
        session, actor_id="actor-1", filters=filters, scoped=None, export_format="csv", limit=10
    )
    rows = list(csv.reader(io.StringIO(result.body.decode("utf-8"))))

    generated = next(r for r in rows if r and r[0] == "# Generated")
    assert re.fullmatch(r"\d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2} (am|pm)", generated[1])
    assert_no_iso_stamp_in_header_rows(rows)
    assert any(r and r[0] == "# Filters" for r in rows)
    assert not any(r and r[0] == "# filter_scope" for r in rows)
    header_idx = next(i for i, r in enumerate(rows) if r and r[0] == "When")
    data = dict(zip(rows[header_idx], rows[header_idx + 1], strict=True))
    assert re.fullmatch(r"\d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2} (am|pm)", data["When"])
    assert data["New value"] == "15 Mar 2026 08:00 pm"
    assert re.fullmatch(r"audit_evidence_\d{4}-\d{2}-\d{2}_\d{4}\.csv", result.filename)

    as_json = export_audit_evidence(
        session, actor_id="actor-1", filters=filters, scoped=None, export_format="json", limit=10
    )
    assert re.search(rb'"generated_at": "\d{4}-\d{2}-\d{2}T[\d:]+Z"', as_json.body)


def test_audit_cell_keeps_a_date_only_value_in_a_time_field() -> None:
    from zoneinfo import ZoneInfo

    from app.services.audit_labels import display_value

    zone = ZoneInfo("Australia/Melbourne")

    assert display_value(None, "start_time", "2026-10-12", zone, export=True) == "12 Oct 2026"
    assert display_value(None, "start_time", "2026-10-12T09:00:00+00:00", zone, export=True) == (
        "12 Oct 2026 08:00 pm"
    )


def test_audit_cell_writes_structured_values_as_plain_text() -> None:
    from zoneinfo import ZoneInfo

    from app.services.audit_labels import display_value

    zone = ZoneInfo("Australia/Melbourne")
    stored = (
        "{'centres': ['Melbourne', 'Sydney'], 'category': None, 'limit_reached': False, "
        "'initiated': True, 'generated_at': '2026-11-09T00:28:03.447650+00:00', "
        "'from': '2026-10-01', 'row_count': 2}"
    )

    cell = display_value(None, "export", stored, zone, export=True)

    assert cell == (
        "Centres: Melbourne, Sydney; Row limit reached: No; Initiated: Yes; "
        "Generated at: 09 Nov 2026 11:28 am; From: 01 Oct 2026; Rows in file: 2"
    )
    assert (
        display_value(None, "export", '{"a_list": ["x", null, true]}', zone, export=True)
        == "A list: x, , Yes"
    )
    assert display_value(None, "note", "{not a dict", zone, export=True) == "not a dict"
    assert (
        display_value(None, "note", "2026-10-12T09:00:00+00:00", zone, export=True)
        == "12 Oct 2026 08:00 pm"
    )


def _card_audit_setup(session: Session):
    from app.tests.card_helpers import make_sevadar_with_card

    centre = Centre(name="Label Centre", code="LBL", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    sevadar, card = make_sevadar_with_card(
        session, centre, first_name="Jane", last_name="Smith", simsv1_sevadar_id=7001
    )
    session.commit()
    return centre, sevadar, card


def test_list_shows_plain_labels_and_references(session: Session, client) -> None:
    centre, sevadar, card = _card_audit_setup(session)
    admin = _make_user(session, "audit.plain.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    record_registered(
        session,
        action="id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=admin.id,
        centre_id=centre.id,
        field="status",
        old_value="DRAFT",
        new_value="LOST",
    )
    record_registered(
        session,
        action="attendance.record",
        entity_type="sevadar_attendance",
        entity_id="not-a-uuid",
        actor_id=admin.id,
        centre_id=centre.id,
        field="start_time",
        new_value="2026-10-12T04:14:00+00:00",
    )
    session.commit()

    csrf = _login(client, admin.username)
    response = client.get(f"{API}/audit-log", params={"limit": 50}, headers={"X-CSRF-Token": csrf})

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    card_item = next(i for i in items if i["action"] == "id_card.transition")
    assert card_item["action_label"] == "Card status changed"
    assert card_item["entity_label"] == "ID card"
    assert card_item["class_label"] == "Change to records"
    assert card_item["source_label"] == "SIMS app"
    assert card_item["field_label"] == "Status"
    assert card_item["old_display"] == "Not printed"
    assert card_item["new_display"] == "Lost"
    assert card_item["entity_reference"] == f"card {sevadar.card_id} · Jane Smith"
    assert card_item["action"] == "id_card.transition"
    assert card_item["old_value"] == "DRAFT"
    attendance = next(i for i in items if i["action"] == "attendance.record")
    assert attendance["field_label"] == "Check-in time"
    assert attendance["new_display"] == "12 Oct 2026, 03:14 pm"
    assert attendance["entity_reference"] == "No reference recorded"
    assert "Reference unavailable" not in response.text


def test_filter_options_carry_labels_and_codes(session: Session, client) -> None:
    admin = _make_user(session, "audit.options.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    csrf = _login(client, admin.username)

    response = client.get(f"{API}/audit-log/filter-options", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 200, response.text
    body = response.json()
    assert {"value": "id_card", "label": "ID card"} in body["entity_types"]
    assert {"value": "DOMAIN_CHANGE", "label": "Change to records"} in body["event_classes"]
    assert {"value": "id_card.revoke", "label": "Card revoked"} in body["actions"]
    assert {"value": "API", "label": "SIMS app"} in body["sources"]
    labels = [option["label"] for option in body["actions"]]
    assert labels == sorted(labels)
    assert len(labels) == len(set(labels))


def test_filter_options_need_the_audit_permission(session: Session, client) -> None:
    user = _make_user(session, "audit.options.nobody")
    csrf = _login(client, user.username)

    response = client.get(f"{API}/audit-log/filter-options", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 403


def test_search_matches_a_sevadar_name_and_the_screen_card_text(session: Session, client) -> None:
    centre, sevadar, card = _card_audit_setup(session)
    admin = _make_user(session, "audit.search.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    record_registered(
        session,
        action="id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id=admin.id,
        centre_id=centre.id,
        field="status",
        old_value="DRAFT",
        new_value="PRINTED",
    )
    record_registered(
        session,
        action="sevadar.update",
        entity_type="sevadar",
        entity_id=sevadar.id,
        actor_id=admin.id,
        centre_id=centre.id,
    )
    session.commit()
    csrf = _login(client, admin.username)

    def search(text: str, **extra: str) -> list[str]:
        response = client.get(
            f"{API}/audit-log",
            params={"entity_reference": text, **extra},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200, response.text
        return [item["entity_type"] for item in response.json()["items"]]

    assert sorted(search("jane smith")) == ["id_card", "sevadar"]
    assert sorted(search("SMITH")) == ["id_card", "sevadar"]
    assert search("jane", entity_type="id_card") == ["id_card"]
    assert search(f"card {sevadar.card_id} · Jane Smith") == ["id_card"]
    assert search("nobody here") == []


def test_list_and_csv_name_internal_ids_in_values(session: Session, client) -> None:
    centre, _, _ = _card_audit_setup(session)
    admin = _make_user(session, "audit.ids.admin")
    _assign(session, admin, Role.NATIONAL_ADMIN)
    stray = "123e4567-e89b-12d3-a456-426614174000"
    record_registered(
        session,
        action="centre.update",
        entity_type="centre",
        entity_id=centre.id,
        actor_id=admin.id,
        centre_id=centre.id,
        field="parent_centre_id",
        new_value=centre.id,
    )
    record_registered(
        session,
        action="centre.update",
        entity_type="centre",
        entity_id=centre.id,
        actor_id=admin.id,
        centre_id=centre.id,
        field="note",
        new_value=stray,
    )
    session.commit()
    csrf = _login(client, admin.username)

    response = client.get(
        f"{API}/audit-log",
        params={"action": "centre.update"},
        headers={"X-CSRF-Token": csrf},
    )

    shown = {i["field"]: i["new_display"] for i in response.json()["items"]}
    assert shown == {"parent_centre_id": "Label Centre", "note": "Internal reference"}
    assert centre.id not in response.text and stray not in response.text
    exported = client.get(
        f"{API}/audit-log/export",
        params={"action": "centre.update", "format": "csv"},
        headers={"X-CSRF-Token": csrf},
    ).text
    assert "Label Centre" in exported and "Internal reference" in exported
    assert stray not in exported
