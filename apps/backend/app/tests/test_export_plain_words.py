"""Exports use plain words: shared code labels, card IDs in the register, short filter text."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime

import pytest
from sqlmodel import Session

from app.models.attendance import AttendanceCaptureMethod, AttendanceSource, SevadarAttendance
from app.models.centre import Centre
from app.models.id_card import IdCard
from app.models.qr_credential import QrCredential, QrCredentialKind, QrCredentialStatus
from app.services.audit_labels import display_value
from app.services.code_labels import classification_text, plain_code
from app.services.filter_description import describe_filters
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_attendance_register_export import API, _assign, _make_centre, _make_user

pytestmark = [pytest.mark.unit]


def test_plain_code_words_for_attendance_and_waitlist_codes() -> None:
    assert plain_code("source", "QR") == "QR code"
    assert plain_code("source", AttendanceSource.MANUAL) == "Manual"
    assert plain_code("capture_method", "CARD_SCAN") == "ID Card/QR Code"
    assert plain_code("capture_method", AttendanceCaptureMethod.MANUAL_ENTRY) == "Manual attendance"
    assert plain_code("capture_method", "IMPORT") == "CSV import"
    assert plain_code("capture_method", "LEGACY_INITIAL") == "Legacy - initial migration"
    assert plain_code("transport_mode", "PUBLIC") == "Public transport"
    assert plain_code("transport_mode", "OWN_CAR") == "Own car"
    assert plain_code("status", "OPEN") == "Open"
    assert plain_code("status", "On Break") == "On Break"
    assert plain_code("status", "OPTOUT") == "Opted out"
    assert plain_code("role", "RELIEF_SEVADAR") == "Relief sevadar"
    assert plain_code("comments", None) == ""
    assert classification_text("TRANSIENT") == "Temporary"
    assert classification_text("INTERNAL_AUDIT_EVIDENCE") == "Internal audit evidence"


def test_activity_log_and_exports_share_the_code_rules() -> None:
    zone = UTC
    assert display_value(None, "source", "QR", zone) == "QR code"
    assert display_value(None, "capture_method", "IMPORT", zone) == "CSV import"
    assert display_value(None, "status", "OPTOUT", zone) == "Opted out"
    assert display_value(None, "transport_mode", "PUBLIC", zone) == "Public transport"


def test_filter_text_drops_a_repeated_centre_and_words_codes(session: Session) -> None:
    parts = describe_filters(
        session,
        {
            "centres": ["Melbourne"],
            "selected_centre": "Melbourne",
            "status": "WAITING",
            "transport_mode": "PUBLIC",
        },
    )
    assert parts == ["Centre: Melbourne", "Status: Waiting", "Transport mode: Public transport"]


def test_register_card_reference_shows_the_card_id(
    authz_client, session: Session, configure_database_centre
) -> None:
    centre: Centre = _make_centre(session, "CRD")
    configure_database_centre(session, centre.id)
    user = _make_user(session, "register-card-ref")
    _assign(session, user, centre.id)
    scanned, card = make_sevadar_with_card(
        session, centre, first_name="Scanned", simsv1_sevadar_id=1
    )
    manual, _ = make_sevadar_with_card(session, centre, first_name="Manual", simsv1_sevadar_id=2)
    unlinked, _ = make_sevadar_with_card(
        session, centre, first_name="Unlinked", simsv1_sevadar_id=3
    )
    credential = QrCredential(
        sevadar_id=scanned.id,
        centre_id=centre.id,
        id_qr_code="code-1",
        kind=QrCredentialKind.OPAQUE,
        status=QrCredentialStatus.ACTIVE,
        issued_at=datetime(2026, 3, 1, tzinfo=UTC),
    )
    session.add(credential)
    session.flush()
    stored_card = session.get(IdCard, card.id)
    assert stored_card is not None
    stored_card.qr_credential_id = credential.id
    session.add(stored_card)
    start = datetime(2026, 3, 15, 9, 0, 0)
    for person, source, method, reference in (
        (scanned, AttendanceSource.QR, AttendanceCaptureMethod.CARD_SCAN, credential.id),
        (manual, AttendanceSource.MANUAL, AttendanceCaptureMethod.MANUAL_ENTRY, None),
        (
            unlinked,
            AttendanceSource.QR,
            AttendanceCaptureMethod.CARD_SCAN,
            "00000000-0000-4000-8000-000000000001",
        ),
    ):
        session.add(
            SevadarAttendance(
                sevadar_id=person.id,
                centre_id=centre.id,
                business_day=date(2026, 3, 15),
                event_time=start,
                start_time=start,
                source=source,
                capture_method=method,
                card_reference=reference,
            )
        )
    session.commit()

    authz_client.set_user(user)
    response = authz_client.get(API, params={"centre_id": centre.id})
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.text)))
    header = next(r for r in rows if r and r[0] == "Sevadar ID")
    by_name = {
        r[header.index("First Name")]: dict(zip(header, r, strict=True))
        for r in rows[rows.index(header) + 1 :]
        if r
    }
    assert by_name["Scanned"]["Card Reference"] == scanned.card_id
    assert by_name["Scanned"]["Source"] == "QR code"
    assert by_name["Scanned"]["Capture Method"] == "ID Card/QR Code"
    assert by_name["Manual"]["Card Reference"] == "Manual entry"
    assert by_name["Manual"]["Capture Method"] == "Manual attendance"
    assert by_name["Unlinked"]["Card Reference"] == ""
    assert "Unavailable" not in response.text
