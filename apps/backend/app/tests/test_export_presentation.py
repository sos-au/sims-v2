from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from sqlmodel import Session

from app.models.centre import Centre
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.sangat import Sangat
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import CertificateType, Sevadar
from app.models.user import User
from app.models.waitlist import WaitlistType
from app.services.export_presentation import (
    centre_name,
    centre_scope,
    certificate_type_name,
    event_name,
    public_export_headers,
    seva_area_path,
    sevadar_reference,
    user_name,
    waitlist_type_name,
)
from app.tests.export_assertions import assert_no_uuid_in_download


@pytest.fixture
def export_world(session: Session):
    centre = Centre(name="Melbourne Regional Centre", code="MEL", state="VIC")
    session.add(centre)
    session.flush()

    event_type = EventType(code="weekly-satsang", name="Weekly Satsang")
    session.add(event_type)
    session.flush()
    event = Event(centre_id=centre.id, event_type_id=event_type.id, name="Weekly Satsang")
    session.add(event)

    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Property",
        code="property",
        depth=0,
    )
    session.add(category)
    session.flush()
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=category.id,
        name="Kitchen",
        code="kitchen",
        depth=1,
    )
    session.add(area)
    session.flush()
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=area.id,
        name="Dishwash",
        code="dishwash",
        depth=2,
    )
    session.add(leaf)

    certificate = CertificateType(centre_id=centre.id, name="Working with Children", code="WWCC")
    waitlist_type = WaitlistType(code="general", name="General Seva", centre_id=centre.id)
    user = User(username="jsmith", first_name=" Jane ", last_name=" Smith ")
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Sam",
        last_name="Person",
        status="ACTIVE",
    )
    session.add_all([certificate, waitlist_type, user, sangat])
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, simsv1_sevadar_id=42)
    session.add(sevadar)
    session.commit()
    return session, centre, event, category, area, leaf, certificate, waitlist_type, user, sevadar


@pytest.mark.unit
def test_centre_scope_uses_full_names(session: Session) -> None:
    centre = Centre(name="Melbourne Regional Centre", code="MEL", state="VIC")
    session.add(centre)
    session.commit()

    assert centre_scope(session, None) == "All centres"
    assert centre_scope(session, {centre.id}) == ["Melbourne Regional Centre"]
    assert centre_name(session, centre.id) == "Melbourne Regional Centre"


@pytest.mark.unit
def test_seva_area_path_uses_full_hierarchy(export_world) -> None:
    session, _, _, _, _, leaf, _, _, _, _ = export_world

    assert seva_area_path(session, leaf.id) == "Property / Kitchen / Dishwash"


@pytest.mark.unit
def test_missing_labels_never_echo_uuid(session: Session) -> None:
    missing = "11111111-1111-4111-8111-111111111111"

    assert centre_name(session, missing) == "Unavailable"
    assert event_name(session, missing) == "Unavailable"
    assert seva_area_path(session, missing) == "Unavailable"
    assert certificate_type_name(session, missing) == "Unavailable"
    assert waitlist_type_name(session, missing) == "Unavailable"
    assert user_name(session, missing) == "Unavailable"
    assert sevadar_reference(session, missing) == "Unavailable"


@pytest.mark.unit
def test_other_public_labels_use_configured_values(export_world) -> None:
    session, centre, event, _, _, _, certificate, waitlist_type, user, sevadar = export_world
    alias = ExternalIdentifierAlias(
        source_system="sims",
        namespace="SVD-MEL",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sevadar",
        external_id="SVD-MEL-000042",
        entity_uuid=sevadar.id,
        site_scope=centre.id,
        valid_from=datetime.now(UTC),
        active_key="sims:SVD-MEL:sevadar:SVD-MEL-000042:" + centre.id,
    )
    session.add(alias)
    session.commit()

    assert event_name(session, event.id) == "Weekly Satsang"
    assert certificate_type_name(session, certificate.id) == "Working with Children"
    assert waitlist_type_name(session, waitlist_type.id) == "General Seva"
    assert user_name(session, user.id) == "Jane Smith"
    assert sevadar_reference(session, sevadar.id) == "SVD-MEL-000042"


@pytest.mark.unit
def test_sevadar_reference_falls_back_to_simsv1_id(export_world) -> None:
    session, _, _, _, _, _, _, _, _, sevadar = export_world

    assert getattr(sevadar, "simsv1_sevadar_id") == 42
    assert sevadar_reference(session, sevadar.id) == "#42"


@pytest.mark.unit
def test_public_export_headers_omit_generation_id() -> None:
    generated_at = datetime(2026, 9, 3, 1, 2, 3, tzinfo=UTC)
    result = SimpleNamespace(
        filename="report.csv",
        checksum_sha256="a" * 64,
        generated_at=generated_at,
        classification="CONFIDENTIAL",
        stream_expires_at=generated_at,
        filter_scope={"centre": "Melbourne Regional Centre"},
        generation_id="must-not-be-emitted",
    )

    headers = public_export_headers(result)

    assert headers == {
        "Content-Disposition": 'attachment; filename="report.csv"',
        "X-Checksum-SHA256": "a" * 64,
        "X-Generated-At": "2026-09-03T01:02:03Z",
        "X-Classification": "CONFIDENTIAL",
        "X-Stream-Expires-At": "2026-09-03T01:02:03Z",
        "X-Filter-Scope": '{"centre": "Melbourne Regional Centre"}',
    }
    assert "X-Generation-Id" not in headers
    assert "X-Filter-Scope" not in public_export_headers(result, include_filter_scope=False)


@pytest.mark.unit
def test_download_assertion_checks_headers_and_archive_members() -> None:
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as outer:
        outer.writestr("safe/report.csv", "Melbourne Regional Centre\n")
        nested = BytesIO()
        with ZipFile(nested, "w", ZIP_DEFLATED) as workbook:
            workbook.writestr("xl/sharedStrings.xml", "<t>11111111-1111-4111-8111-111111111111</t>")
        outer.writestr("nested.xlsx", nested.getvalue())

    response = SimpleNamespace(
        headers={"content-type": "application/zip", "x-checksum": "a" * 64},
        content=archive.getvalue(),
    )

    with pytest.raises(AssertionError):
        assert_no_uuid_in_download(response)


@pytest.mark.unit
def test_download_assertion_accepts_non_uuid_checksum_and_text() -> None:
    response = SimpleNamespace(
        headers={"content-type": "text/csv", "x-checksum": "a" * 64},
        content=b"Melbourne Regional Centre\nrows:2\n",
    )

    assert_no_uuid_in_download(response)


@pytest.mark.unit
def test_download_assertion_rejects_bomless_utf16_uuid() -> None:
    response = SimpleNamespace(
        headers={"content-type": "text/plain"},
        content="11111111-1111-4111-8111-111111111111".encode("utf-16-le"),
    )

    with pytest.raises(AssertionError):
        assert_no_uuid_in_download(response)
