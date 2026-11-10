"""Plain words for the activity log: labels, display values and references."""

from __future__ import annotations

import csv
import io
import json
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event
from sqlmodel import Session

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.qr_credential import (
    QrCredential,
    QrCredentialKind,
    QrCredentialStatus,
)
from app.models.user import User
from app.services.audit_contract import AuditEventClass, AuditSource
from app.services.audit_explorer import (
    AuditQueryFilters,
    entity_references_for_rows,
    export_audit_evidence,
)
from app.services.audit_labels import (
    ACTION_LABELS,
    REASON_LABELS,
    action_label,
    class_label,
    display_value,
    entity_label,
    field_label,
    reason_text,
    redaction_policy_label,
    source_label,
)
from app.services.audit_registry import ACTION_CATALOG
from app.services.audit_service import record_registered
from app.tests.card_helpers import make_sevadar_with_card

ZONE = ZoneInfo("Australia/Melbourne")
pytestmark = [pytest.mark.regression]


@pytest.mark.unit
def test_every_event_class_and_source_has_a_plain_label() -> None:
    assert {c.value: class_label(c.value) for c in AuditEventClass} == {
        "DOMAIN_CHANGE": "Change to records",
        "CONFIG": "Setting change",
        "SECURITY_DECISION": "Security decision",
        "ACCESS_ACTIVITY": "Viewing or export",
        "SYSTEM_IMPORT": "System or import",
    }
    assert {s.value: source_label(s.value) for s in AuditSource} == {
        "UNKNOWN": "Not recorded",
        "API": "SIMS app",
        "IMPORT": "Import",
        "SYSTEM": "System",
        "MIGRATION": "Data migration",
        "SUPPORT": "Support",
    }


@pytest.mark.unit
def test_every_registered_action_has_a_plain_label_without_codes() -> None:
    assert set(ACTION_CATALOG) <= set(ACTION_LABELS)
    for code in ACTION_CATALOG:
        label = action_label(code)
        assert "_" not in label and "." not in label, code
        assert label[0].isupper(), code


@pytest.mark.unit
def test_action_labels_for_card_and_common_actions() -> None:
    assert action_label("id_card.qr_reset") == "QR code reset"
    assert action_label("id_card.revoke") == "Card revoked"
    assert action_label("id_card.reinstate") == "Card reinstated"
    assert action_label("id_card.issue_new") == "New card issued"
    assert action_label("attendance.record") == "Attendance recorded"
    assert action_label("user.role_grant") == "Role given to user"


@pytest.mark.unit
def test_unknown_action_is_made_from_its_words() -> None:
    assert action_label("widget.size_change") == "Widget Size Change"


@pytest.mark.unit
def test_entity_and_field_labels_with_fallback() -> None:
    assert entity_label("id_card") == "ID card"
    assert entity_label("qr_credential") == "QR code"
    assert entity_label("sevadar_attendance") == "Attendance"
    assert entity_label("gift_basket") == "Gift basket"
    assert field_label("start_time") == "Check-in time"
    assert field_label("end_time") == "Check-out time"
    assert field_label("token") == "QR code"
    assert field_label("handed_over_at") == "Handed over at"
    assert field_label("favourite_colour") == "Favourite colour"
    assert field_label(None) == ""


@pytest.mark.unit
def test_display_values_are_plain_words() -> None:
    def show(entity: str | None, field: str | None, value: str | None) -> str:
        return display_value(entity, field, value, ZONE)

    assert show("id_card", "status", "DRAFT") == "Not printed"
    assert show("id_card", "status", "DAMAGED_RETURNED") == "Card damaged and returned"
    assert show("sevadar", "status", "ACTIVE") == "Active"
    assert show("id_card", "handed_over_to", "SELF") == "The sevadar"
    assert show("id_card", "handed_over_to", "OTHER") == "Someone else"
    assert show("id_card", "handed_to", "SELF") == "The sevadar"
    assert show("id_card", "handed_to", "OTHER") == "Someone else"
    assert show(None, "is_active", "True") == "Yes"
    assert show(None, "is_active", "false") == "No"
    assert show(None, "note", None) == ""
    assert show(None, "token", "[REDACTED]") == "Hidden for security"
    assert show(None, "reference", "[INTERNAL_REFERENCE]") == "Internal reference"
    assert show(None, "stage", "IN_REVIEW") == "In Review"
    assert show("centre", "state", "VIC") == "VIC"
    assert show(None, "start_time", "2026-10-12T04:14:00+00:00") == "12 Oct 2026, 03:14 pm"
    assert show(None, "handed_over_at", "2026-10-12 04:14:00") == "12 Oct 2026, 03:14 pm"
    assert show(None, "start_date", "2026-10-12") == "12 Oct 2026"
    assert show(None, "start_time", "2026-10-12") == "12 Oct 2026"
    assert show(None, "languages", "['Hindi', 'Punjabi']") == "Hindi, Punjabi"
    assert show(None, "export", "{'status': 'ACTIVE', 'is_active': True, 'note': None}") == (
        "Status: Active; Active: Yes"
    )


@pytest.mark.unit
def test_print_batch_values_use_plain_labels() -> None:
    stored = (
        "{'format': 'PAPER_PDF', 'items': 1, 'placeholder_count': 1, "
        "'placeholder_sources': ['PLACEHOLDER_FEMALE'], 'template_key': 'PERMANENT'}"
    )
    assert display_value("id_card_batch", "output_format", stored, ZONE, export=True) == (
        "Format: Paper (PDF); Cards in batch: 1; Placeholder photos used: 1; "
        "Placeholder photo: Female placeholder; Card template: Permanent card"
    )
    badgy = (
        "{'format': 'BADGY_XLSX', "
        "'placeholder_sources': ['PLACEHOLDER_MALE', 'PLACEHOLDER_NEUTRAL']}"
    )
    assert display_value("id_card_batch", "output_format", badgy, ZONE) == (
        "Format: Badgy (Excel); Placeholder photo: Male placeholder, Neutral placeholder"
    )


@pytest.mark.unit
def test_redaction_policies_have_plain_labels() -> None:
    assert redaction_policy_label("default-v1") == "Standard"
    assert redaction_policy_label("security-v2") == "Security"
    assert redaction_policy_label("other-v3") == "other-v3"


@pytest.mark.unit
def test_display_value_uses_the_export_date_format_for_files() -> None:
    stamp = "2026-10-12T04:14:00+00:00"
    assert display_value(None, "start_time", stamp, ZONE) == "12 Oct 2026, 03:14 pm"
    assert display_value(None, "start_time", stamp, ZONE, export=True) == "12 Oct 2026 03:14 pm"


@pytest.mark.unit
def test_cut_off_python_text_loses_its_punctuation() -> None:
    cut = "{'centres': ['Melbourne', 'Sydney'], 'rows': 2, 'note': 'long te"
    shown = display_value(None, "export", cut, ZONE)
    assert not any(character in shown for character in "{}[]'\"")
    assert "Melbourne" in shown


def _make_centre(session: Session) -> Centre:
    centre = Centre(name="Ref Centre", code="REF", state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    return centre


def _statement_counter(session: Session):
    counts = {"n": 0}

    def count(*_args: object) -> None:
        counts["n"] += 1

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    return counts, lambda: event.remove(engine, "before_cursor_execute", count)


def _rows(entity_type: str, ids: list[str]) -> list[object]:
    from types import SimpleNamespace

    return [SimpleNamespace(entity_type=entity_type, entity_id=i) for i in ids]


@pytest.mark.integration
def test_references_name_the_card_sevadar_and_qr_code(session: Session) -> None:
    centre = _make_centre(session)
    sevadar, card = make_sevadar_with_card(
        session, centre, first_name="Jane", last_name="Smith", simsv1_sevadar_id=7001
    )
    qr = QrCredential(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        id_qr_code="code-1",
        kind=QrCredentialKind.OPAQUE,
        status=QrCredentialStatus.ACTIVE,
        issued_at=card.issued_at,
    )
    session.add(qr)
    session.commit()
    rows = [*_rows("id_card", [card.id]), *_rows("qr_credential", [qr.id])]
    rows += _rows("sevadar", [sevadar.id])

    references = entity_references_for_rows(session, rows)

    assert references[("id_card", card.id)] == f"card {sevadar.card_id} · Jane Smith"
    assert references[("qr_credential", qr.id)] == f"Jane Smith (card {sevadar.card_id})"
    assert references[("sevadar", sevadar.id)] == "SVD-REF-000001 · Jane Smith"
    assert "code-1" not in "".join(references.values())


@pytest.fixture
def session(migrated_session: Session) -> Session:
    return migrated_session


@pytest.mark.integration
def test_reference_lookups_do_not_grow_with_the_page(session: Session) -> None:
    centre = _make_centre(session)
    card_ids: list[str] = []
    sevadar_ids: list[str] = []
    for index in range(30):
        sevadar, card = make_sevadar_with_card(
            session, centre, first_name=f"Person{index}", simsv1_sevadar_id=8000 + index
        )
        card_ids.append(card.id)
        sevadar_ids.append(sevadar.id)
    session.commit()
    small = _rows("id_card", card_ids[:2]) + _rows("sevadar", sevadar_ids[:2])
    large = _rows("id_card", card_ids) + _rows("sevadar", sevadar_ids)

    counts, stop = _statement_counter(session)
    try:
        entity_references_for_rows(session, small)
        small_count = counts["n"]
        counts["n"] = 0
        references = entity_references_for_rows(session, large)
        large_count = counts["n"]
    finally:
        stop()

    assert len(references) == 60
    assert large_count == small_count
    assert large_count <= 8


@pytest.mark.integration
def test_csv_says_the_same_words_as_the_screen(session: Session) -> None:
    centre = _make_centre(session)
    session.add(User(id="actor-1", username="actor-1"))
    session.flush()
    sevadar, card = make_sevadar_with_card(
        session, centre, first_name="Jane", last_name="Smith", simsv1_sevadar_id=7002
    )
    record_registered(
        session,
        action="id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id="actor-1",
        field="status",
        old_value="PRINTED",
        new_value="LOST",
        reason="card_retired",
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id=card.id),
        scoped=None,
        export_format="csv",
        limit=10,
    )

    rows = list(csv.reader(io.StringIO(result.body.decode("utf-8"))))
    head = next(i for i, r in enumerate(rows) if r and r[0] == "When")
    data = dict(zip(rows[head], rows[head + 1], strict=True))
    assert data["Record type"] == "ID card"
    assert data["Record"] == f"card {sevadar.card_id} · Jane Smith"
    assert data["Action"] == "Card status changed"
    assert data["Kind of activity"] == "Change to records"
    assert data["Source"] == "SIMS app"
    assert data["Field"] == "Status"
    assert (data["Old value"], data["New value"]) == ("Printed", "Lost")
    assert data["Reason"] == "Card taken out of use"
    assert data["Redaction policy"] == "Standard"
    text = result.body.decode("utf-8")
    for code in ("DOMAIN_CHANGE", "id_card.", "PRINTED", "'"):
        assert code not in text.split("# Filters", 1)[1].split("\n", 1)[1], code


@pytest.mark.integration
def test_json_export_keeps_codes_and_has_no_plain_word_fields(session: Session) -> None:
    centre = _make_centre(session)
    _, card = make_sevadar_with_card(session, centre)
    session.add(User(id="actor-1", username="actor-1"))
    session.flush()
    record_registered(
        session,
        action="id_card.transition",
        entity_type="id_card",
        entity_id=card.id,
        actor_id="actor-1",
        field="status",
        old_value="PRINTED",
        new_value="LOST",
    )
    session.commit()

    result = export_audit_evidence(
        session,
        actor_id="actor-1",
        filters=AuditQueryFilters(entity_id=card.id),
        scoped=None,
        export_format="json",
        limit=10,
    )

    item = json.loads(result.body)["items"][0]
    assert item["action"] == "id_card.transition"
    assert item["event_class"] == "DOMAIN_CHANGE"
    assert (item["old_value"], item["new_value"]) == ("PRINTED", "LOST")
    assert not {"action_label", "old_display", "reason_display"} & set(item)


@pytest.mark.unit
def test_all_caps_free_text_stays_as_stored() -> None:
    assert display_value("sangat", "last_name", "SMITH", ZONE) == "SMITH"
    assert display_value("sangat", "note", "DO NOT CALL", ZONE) == "DO NOT CALL"
    assert display_value("waitlist_entry", "status", "WAITING", ZONE) == "Waiting"
    assert display_value("rotation_cycle", "stage", "IN_REVIEW", ZONE) == "In Review"
    assert display_value("id_card", "status", "LOST", ZONE) == "Lost"
    assert display_value(None, "source", "API", ZONE) == "SIMS app"
    assert display_value(None, "event_class", "CONFIG", ZONE) == "Setting change"


@pytest.mark.unit
def test_unknown_internal_ids_show_as_internal_reference() -> None:
    uuid = "123e4567-e89b-12d3-a456-426614174000"
    assert display_value(None, "note", uuid, ZONE) == "Internal reference"
    assert display_value(None, "note", f"linked:{uuid}", ZONE) == "linked:Internal reference"
    assert display_value(None, "centre_id", uuid, ZONE, ids={uuid: "Melbourne"}) == "Melbourne"


@pytest.mark.integration
def test_page_ids_resolve_to_names_with_one_query_per_kind(session: Session) -> None:
    from types import SimpleNamespace

    from app.services.audit_explorer import value_ids_for_rows

    centre = _make_centre(session)
    sevadars = []
    for index in range(20):
        sevadar, card = make_sevadar_with_card(
            session, centre, first_name=f"Person{index}", simsv1_sevadar_id=9000 + index
        )
        sevadars.append((sevadar, card))
    session.commit()

    centre_id = centre.id
    ident = [(s.id, c.id, s.card_id) for s, c in sevadars]

    def rows_for(count: int) -> list[object]:
        rows: list[object] = []
        for sevadar_id, card_id, _ in ident[:count]:
            for field, value, entity in (
                ("centre_id", centre_id, "sevadar"),
                ("sevadar_id", sevadar_id, "qr_credential"),
                ("replaced_by_id", card_id, "id_card"),
            ):
                rows.append(
                    SimpleNamespace(
                        field=field, old_value=None, new_value=value, entity_type=entity
                    )
                )
        return rows

    counts, stop = _statement_counter(session)
    try:
        value_ids_for_rows(session, rows_for(2))
        small = counts["n"]
        counts["n"] = 0
        names = value_ids_for_rows(session, rows_for(20))
        large = counts["n"]
    finally:
        stop()

    assert large == small
    assert large <= 5
    assert names[centre_id] == "Ref Centre"
    assert names[ident[0][0]].startswith("Person0 Holder (")
    assert names[ident[0][1]] == f"card {ident[0][2]}"


@pytest.mark.unit
def test_code_fields_become_words_and_free_text_stays() -> None:
    assert display_value("seva", "status", "ON_HOLD", ZONE) == "On hold"
    assert display_value("rotation_proposal", "proposal_status", "FINALISED", ZONE) == "Finalised"
    assert display_value("thing", "output_format", "BADGY", ZONE) == "Badgy"
    assert display_value("thing", "widget_code", "RED_ALERT", ZONE) == "Red alert"
    assert display_value("sangat", "first_name", "SMITH", ZONE) == "SMITH"
    assert display_value("sangat", "reason", "WAITING", ZONE) == "WAITING"
    assert display_value("sangat", "address", "ON_HOLD", ZONE) == "On Hold"


@pytest.mark.unit
@pytest.mark.parametrize(("code", "words"), sorted(REASON_LABELS.items()))
def test_system_reason_codes_read_as_plain_words(code: str, words: str) -> None:
    assert reason_text(code) == words
    assert reason_text(f"  {code} ") == words


@pytest.mark.unit
def test_named_reason_examples() -> None:
    assert reason_text("accepted") == "Accepted"
    assert reason_text("rejected") == "Refused"
    assert reason_text("sevadar_not_found") == "Sevadar not found"
    assert reason_text("totp_assurance") == "Second sign-in step needed"
    assert reason_text("card_retired") == "Card taken out of use"


@pytest.mark.unit
@pytest.mark.parametrize(
    "typed", ["Card lost at the gate", "card_lost", "lost", "Accepted", "ACCEPTED", "rejected!"]
)
def test_typed_and_unknown_reasons_stay_as_stored(typed: str) -> None:
    assert reason_text(typed) == typed
