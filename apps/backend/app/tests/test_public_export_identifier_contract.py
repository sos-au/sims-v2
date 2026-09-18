"""Real-route regression matrix for public download identifiers."""

from __future__ import annotations

import base64
import re
import zlib
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from types import SimpleNamespace
from typing import Callable
from zipfile import BadZipFile, ZipFile

import pytest
from openpyxl import load_workbook
from PIL import Image
from sqlmodel import Session, select

from app.main import app
from app.models.attendance import AttendanceSource, SevadarAttendance
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family, FamilySangat
from app.models.file import File
from app.models.id_card import IdCard, IdCardTemplate
from app.models.rotation import (
    CycleStatus,
    ProposalAction,
    ProposalStatus,
    RotationCycle,
    RotationProposal,
)
from app.models.sangat import Sangat, TitleEnum
from app.models.sangat_attendance import SangatAttendance
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.seva_demand import SevaDemand
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistEntry, WaitlistStatus, WaitlistType
from app.storage import get_storage
from app.tests.export_assertions import assert_no_uuid_in_download

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


DOWNLOAD_ENDPOINTS = {
    "attendance_dashboard",
    "attendance_register",
    "audit_csv",
    "audit_json",
    "family_list",
    "id_card_list",
    "id_card_paper",
    "id_card_badgy",
    "allocation_report",
    "attendance_report",
    "certificate_report",
    "compliance_report",
    "induction_report",
    "seva_report",
    "rotation_feedback",
    "rotation_final",
    "rotation_final_zip",
    "sangat_attendance",
    "sangat_bulk",
    "sangat_list",
    "seva_assignment",
    "sevadar_bulk",
    "sevadar_profile_bulk",
    "sevadar_list",
    "sevadar_profile",
    "waitlist",
}

EXPECTED_DOWNLOAD_ROUTES = {
    "attendance_dashboard": ("GET", f"{API}/attendance/dashboard/export"),
    "attendance_register": ("GET", f"{API}/attendance/register/export"),
    "audit_csv": ("GET", f"{API}/audit-log/export"),
    "audit_json": ("GET", f"{API}/audit-log/export"),
    "family_list": ("GET", f"{API}/families/export"),
    "id_card_list": ("GET", f"{API}/id-cards/export"),
    "id_card_paper": ("POST", f"{API}/id-cards/paper-print"),
    "id_card_badgy": ("POST", f"{API}/id-cards/badgy-print"),
    "allocation_report": ("GET", f"{API}/reports/allocation/export"),
    "attendance_report": ("GET", f"{API}/reports/attendance/export"),
    "certificate_report": ("GET", f"{API}/reports/certificates/export"),
    "compliance_report": ("GET", f"{API}/reports/compliance/export"),
    "induction_report": ("GET", f"{API}/reports/induction/export"),
    "seva_report": ("GET", f"{API}/reports/seva/export"),
    "rotation_feedback": ("GET", f"{API}/rotation/cycles/{{cycle_id}}/feedback-form"),
    "rotation_final": ("GET", f"{API}/rotation/cycles/{{cycle_id}}/final-rotations"),
    "rotation_final_zip": ("GET", f"{API}/rotation/cycles/{{cycle_id}}/final-rotations/zip"),
    "sangat_attendance": ("GET", f"{API}/sangat-attendance/export"),
    "sangat_bulk": ("POST", f"{API}/sangat/bulk/export"),
    "sangat_list": ("GET", f"{API}/sangat/export"),
    "seva_assignment": ("GET", f"{API}/seva/export"),
    "sevadar_bulk": ("POST", f"{API}/sevadars/bulk/export"),
    "sevadar_profile_bulk": ("POST", f"{API}/sevadars/bulk/profile-export"),
    "sevadar_list": ("GET", f"{API}/sevadars/export"),
    "sevadar_profile": ("GET", f"{API}/sevadars/{{sevadar_id}}/profile/export"),
    "waitlist": ("GET", f"{API}/waitlist/export"),
}


@dataclass(frozen=True)
class ExportCase:
    request: Callable[[object], object]
    expected_labels: tuple[str, ...]
    expected_header_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatrixFixture:
    centre: Centre
    user: User
    sangat: Sangat
    sevadar: Sevadar
    event: Event
    category: SevaArea
    area: SevaArea
    leaf: SevaArea
    certificate_type: CertificateType
    cycle: RotationCycle
    id_card_id: str
    waitlist_type: WaitlistType


def _header_payload(response) -> bytes:
    return "\n".join(f"{key}:{value}" for key, value in response.headers.items()).encode()


def _inspectable_payload(response) -> bytes:
    chunks: list[bytes] = []

    def collect(payload: bytes) -> None:
        chunks.append(payload)
        decoded_pdf = []
        for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", payload, re.DOTALL):
            raw_stream = stream.strip()
            try:
                decoded_pdf.append(zlib.decompress(raw_stream))
                continue
            except zlib.error:
                pass
            try:
                decoded_pdf.append(zlib.decompress(base64.a85decode(raw_stream, adobe=True)))
            except ValueError, zlib.error:
                pass
        chunks.extend(decoded_pdf)
        try:
            archive = ZipFile(BytesIO(payload))
        except BadZipFile:
            return
        with archive:
            names = archive.namelist()
            if "xl/workbook.xml" in names:
                workbook = load_workbook(BytesIO(payload), read_only=True, data_only=True)
                for sheet in workbook.worksheets:
                    chunks.extend(
                        str(value).encode()
                        for row in sheet.iter_rows(values_only=True)
                        for value in row
                        if value is not None
                    )
                workbook.close()
            for member in archive.infolist():
                chunks.append(member.filename.encode())
                collect(archive.read(member))

    collect(response.content)
    return b"\n".join(chunks)


def _jpeg_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (800, 1000), color=(40, 80, 120)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _add_profile_photo(session: Session, sevadar: Sevadar, sangat: Sangat) -> None:
    raw = _jpeg_bytes()
    storage = get_storage()
    key = f"test/{sangat.id}/photo.jpg"
    storage.save(key, raw, "image/jpeg")
    photo = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="photo",
        storage_key=key,
        original_filename="photo.jpg",
        content_type="image/jpeg",
        size_bytes=len(raw),
        checksum="abc",
        variant="master",
        image_width=800,
        image_height=1000,
    )
    session.add(photo)
    session.flush()
    sevadar.photo_file_id = photo.id
    session.add(sevadar)


def _assign_national_admin(session: Session, user: User) -> None:
    role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))


def _matrix_fixture(authz_client, session: Session) -> MatrixFixture:
    centre = Centre(
        name="Matrix Centre",
        code="MAT",
        state="VIC",
        street_address="2 Boundary Road",
        suburb="Carrum Downs",
        postcode="3201",
    )
    user = User(username="public-export-matrix", email="matrix@sims.org.au")
    session.add_all([centre, user])
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    _assign_national_admin(session, user)

    event_type = EventType(code="matrix_regular", name="Matrix regular")
    session.add(event_type)
    session.flush()
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Matrix Seva",
        code="MAT.CATEGORY",
        depth=0,
    )
    session.add(category)
    session.flush()
    area = SevaArea(
        parent_centre_id=centre.id,
        parent_id=category.id,
        event_type_id=event_type.id,
        name="Matrix Area",
        code="MAT.AREA",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre.id,
        parent_id=area.id,
        event_type_id=event_type.id,
        name="Matrix Leaf",
        code="MAT.LEAF",
        depth=2,
    )
    session.add_all([area, leaf])
    session.flush()
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Matrix Event",
        start_date=date(2026, 3, 1),
        end_date=date(2026, 3, 31),
    )
    sangat = Sangat(
        centre_id=centre.id,
        title=TitleEnum.MS,
        first_name="Asha",
        last_name="Matrix",
        status="ACTIVE",
        mobile="0400000000",
    )
    session.add_all([event, sangat])
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        status=SevadarStatus.ACTIVE,
        simsv1_sevadar_id=314,
        induction_completed=True,
        induction_completed_at=date(2026, 1, 15),
    )
    session.add(sevadar)
    session.flush()
    _add_profile_photo(session, sevadar, sangat)
    session.add_all(
        [
            Seva(sevadar_id=sevadar.id, event_id=event.id, seva_area_id=leaf.id),
            SevaDemand(event_id=event.id, seva_area_id=leaf.id, required_count=2),
            SevadarAttendance(
                sevadar_id=sevadar.id,
                centre_id=centre.id,
                seva_area_id=leaf.id,
                business_day=date(2026, 3, 15),
                event_time=datetime(2026, 3, 15, 9),
                start_time=datetime(2026, 3, 15, 9),
                end_time=datetime(2026, 3, 15, 12),
                event_end_time=datetime(2026, 3, 15, 12),
                source=AttendanceSource.MANUAL,
            ),
            SangatAttendance(
                centre_id=centre.id,
                attendance_date=date(2026, 3, 15),
                cars=3,
                adults_main_hall=10,
                comments="Matrix count",
            ),
        ]
    )
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Matrix Certificate",
        code="MATCERT",
        requires_expiry=True,
        show_on_report=True,
    )
    session.add(certificate_type)
    session.flush()
    session.add(
        SevadarCertificate(
            sevadar_id=sevadar.id,
            certificate_type_id=certificate_type.id,
            id_number="MAT-001",
            expiry_date=date(2027, 1, 1),
        )
    )
    family = Family(centre_id=centre.id, suburb="Carrum Downs", state="VIC", postcode="3201")
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id, relationship="PRIMARY"))
    waitlist_type = WaitlistType(code="MATRIX", name="Matrix waitlist", centre_id=centre.id)
    session.add(waitlist_type)
    session.flush()
    session.add(
        WaitlistEntry(
            sangat_id=sangat.id,
            waitlist_type_id=waitlist_type.id,
            centre_id=centre.id,
            position=1,
            status=WaitlistStatus.WAITING,
            original_waitlisted_at=date(2026, 1, 1),
            is_available=True,
        )
    )
    cycle = RotationCycle(
        centre_id=centre.id,
        category_area_id=category.id,
        name="Matrix Rotation",
        cycle_year=2026,
        status=CycleStatus.DRAFT,
    )
    session.add(cycle)
    session.flush()
    session.add(
        RotationProposal(
            rotation_cycle_id=cycle.id,
            sangat_id=sangat.id,
            current_seva_area_id=area.id,
            action=ProposalAction.ROTATE,
            status=ProposalStatus.DRAFT,
        )
    )
    session.add(
        AuditLog(
            entity_type="sevadar",
            entity_id=sevadar.id,
            action="matrix.export",
            actor_id=user.id,
            centre_id=centre.id,
            field="status",
            new_value="Active",
        )
    )
    session.add(
        IdCardTemplate(
            centre_id=centre.id,
            template_key="PERMANENT",
            version="v1",
            sos_label="SOS",
            return_address_label="If lost/found, please return to:",
            badgy_barcode_template="{token}",
            badgy_local_root=r"C:\SIMS-CardPrint",
            card_id_column="Text5",
            is_approved=True,
            is_active=True,
        )
    )
    session.commit()
    authz_client.set_user(user)
    card_response = authz_client.post(
        f"{API}/id-cards",
        json={"sevadar_id": sevadar.id, "initial_status": "READY"},
    )
    assert card_response.status_code == 201, card_response.text
    card = session.get(IdCard, card_response.json()["id"])
    assert card is not None
    # Keep the active credential unbound so print tests cover first materialisation.
    card.qr_credential_id = None
    session.add(card)
    session.commit()
    return MatrixFixture(
        centre=centre,
        user=user,
        sangat=sangat,
        sevadar=sevadar,
        event=event,
        category=category,
        area=area,
        leaf=leaf,
        certificate_type=certificate_type,
        cycle=cycle,
        id_card_id=card.id,
        waitlist_type=waitlist_type,
    )


def _cases(f: MatrixFixture) -> dict[str, ExportCase]:
    centre, person, sid, event = f.centre.name, "Asha Matrix", f.sevadar.id, f.event.name
    first_last = ("Asha", "Matrix")
    public_ref = "SVD-MAT-000001"
    report_params = {"centre_id": f.centre.id}
    return {
        "attendance_dashboard": ExportCase(
            lambda c: c.get(f"{API}/attendance/dashboard/export", params=report_params), (person,)
        ),
        "attendance_register": ExportCase(
            lambda c: c.get(f"{API}/attendance/register/export", params=report_params),
            (*first_last, centre),
        ),
        "audit_csv": ExportCase(
            lambda c: c.get(f"{API}/audit-log/export", params={"format": "csv"}),
            (centre, public_ref),
        ),
        "audit_json": ExportCase(
            lambda c: c.get(f"{API}/audit-log/export", params={"format": "json"}),
            (centre,),
        ),
        "family_list": ExportCase(
            lambda c: c.get(f"{API}/families/export", params=report_params), (centre, person)
        ),
        "id_card_list": ExportCase(
            lambda c: c.get(f"{API}/id-cards/export", params=report_params),
            (*first_last, centre, public_ref),
        ),
        "id_card_paper": ExportCase(
            lambda c: c.post(
                f"{API}/id-cards/paper-print",
                json={"centre_id": f.centre.id, "sevadar_ids": [sid]},
            ),
            (),
            ("MAT-ID-",),
        ),
        "id_card_badgy": ExportCase(
            lambda c: c.post(
                f"{API}/id-cards/badgy-print",
                json={"centre_id": f.centre.id, "sevadar_ids": [sid]},
            ),
            ("Asha", "Matrix", "Matrix Centre"),
            ("MAT-ID-",),
        ),
        "allocation_report": ExportCase(
            lambda c: c.get(
                f"{API}/reports/allocation/export",
                params={"centre_id": f.centre.id, "event_id": f.event.id},
            ),
            (centre, event, f.leaf.name),
        ),
        "attendance_report": ExportCase(
            lambda c: c.get(f"{API}/reports/attendance/export", params=report_params), (person,)
        ),
        "certificate_report": ExportCase(
            lambda c: c.get(
                f"{API}/reports/certificates/export",
                params={"centre_id": f.centre.id, "certificate_type_id": f.certificate_type.id},
            ),
            (*first_last, centre, public_ref),
        ),
        "compliance_report": ExportCase(
            lambda c: c.get(
                f"{API}/reports/compliance/export",
                params={**report_params, "certificate_type_id": f.certificate_type.id},
            ),
            (*first_last, centre, public_ref),
        ),
        "induction_report": ExportCase(
            lambda c: c.get(f"{API}/reports/induction/export", params=report_params),
            (*first_last, centre, public_ref),
        ),
        "seva_report": ExportCase(
            lambda c: c.get(f"{API}/reports/seva/export", params=report_params),
            (*first_last, centre),
        ),
        "rotation_feedback": ExportCase(
            lambda c: c.get(f"{API}/rotation/cycles/{f.cycle.id}/feedback-form"),
            ("Asha", "Matrix"),
            ("feedback_Matrix_Rotation_2026.xlsx",),
        ),
        "rotation_final": ExportCase(
            lambda c: c.get(f"{API}/rotation/cycles/{f.cycle.id}/final-rotations"),
            ("Asha", "Matrix", "Matrix Area"),
            ("final_rotations_2026.xlsx",),
        ),
        "rotation_final_zip": ExportCase(
            lambda c: c.get(f"{API}/rotation/cycles/{f.cycle.id}/final-rotations/zip"),
            ("Asha", "Matrix", "Matrix Area"),
            ("final_rotations_2026.zip",),
        ),
        "sangat_attendance": ExportCase(
            lambda c: c.get(f"{API}/sangat-attendance/export", params=report_params), (centre,)
        ),
        "sangat_bulk": ExportCase(
            lambda c: c.post(
                f"{API}/sangat/bulk/export",
                json={"centre_id": f.centre.id, "ids": [f.sangat.id]},
            ),
            (*first_last, centre),
        ),
        "sangat_list": ExportCase(
            lambda c: c.get(f"{API}/sangat/export", params=report_params),
            (*first_last, centre),
        ),
        "seva_assignment": ExportCase(
            lambda c: c.get(f"{API}/seva/export", params=report_params),
            (*first_last, centre),
        ),
        "sevadar_bulk": ExportCase(
            lambda c: c.post(
                f"{API}/sevadars/bulk/export",
                json={"centre_id": f.centre.id, "ids": [f.sevadar.id]},
            ),
            (*first_last, centre),
        ),
        "sevadar_profile_bulk": ExportCase(
            lambda c: c.post(
                f"{API}/sevadars/bulk/profile-export",
                json={"centre_id": f.centre.id, "ids": [f.sevadar.id]},
            ),
            ("Matrix Certificate",),
            ("sevadar_profiles.zip",),
        ),
        "sevadar_list": ExportCase(
            lambda c: c.get(f"{API}/sevadars/export", params=report_params),
            (*first_last, centre),
        ),
        "sevadar_profile": ExportCase(
            lambda c: c.get(f"{API}/sevadars/{sid}/profile/export"),
            ("Matrix Certificate",),
            ("sevadar-SVD-MAT-000001.pdf",),
        ),
        "waitlist": ExportCase(
            lambda c: c.get(f"{API}/waitlist/export", params=report_params),
            (*first_last, centre),
        ),
    }


@pytest.mark.parametrize("endpoint", sorted(DOWNLOAD_ENDPOINTS))
def test_download_endpoint_public_identifiers(endpoint, authz_client, session: Session) -> None:
    fixture = _matrix_fixture(authz_client, session)
    case = _cases(fixture)[endpoint]
    response = case.request(authz_client)
    assert response.status_code == 200, response.text
    header_payload = _header_payload(response)
    body_payload = _inspectable_payload(response)
    assert_no_uuid_in_download(SimpleNamespace(content=body_payload, headers=response.headers))
    for label in case.expected_header_labels:
        assert label.encode() in header_payload
    for label in case.expected_labels:
        assert label.encode() in body_payload


def test_inspectable_payload_includes_decompressed_pdf_stream() -> None:
    compressed = zlib.compress(b"Decoded Matrix Centre")
    response = SimpleNamespace(
        content=b"%PDF-1.3\nstream\n" + compressed + b"\nendstream\n%%EOF",
        headers={"content-type": "application/pdf"},
    )

    assert b"Decoded Matrix Centre" in _inspectable_payload(response)


DOWNLOAD_MEDIA_TYPES = frozenset(
    {
        "text/csv",
        "application/pdf",
        "application/zip",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
)
NON_DOWNLOAD_OPENAPI_PATHS = frozenset(
    {
        f"{API}/files/{{file_id}}",
        f"{API}/id-cards/print-candidates",
        f"{API}/rotation/cycles/{{cycle_id}}/feedback/upload",
        f"{API}/sevadars/{{sevadar_id}}/photo",
        f"{API}/sevadars/{{sevadar_id}}/certificates/{{certificate_id}}/evidence",
    }
)


def _openapi_download_operations() -> set[tuple[str, str]]:
    expected = set(EXPECTED_DOWNLOAD_ROUTES.values())
    operations = set()
    for path, definition in app.openapi()["paths"].items():
        if path in NON_DOWNLOAD_OPENAPI_PATHS:
            continue
        for method, operation in definition.items():
            if method not in {"get", "post"}:
                continue
            media_types = {
                media_type
                for response in operation.get("responses", {}).values()
                for media_type in response.get("content", {})
            }
            if (method.upper(), path) in expected or media_types & DOWNLOAD_MEDIA_TYPES:
                operations.add((method.upper(), path))
    return operations


def test_download_endpoint_inventory_is_complete() -> None:
    expected_routes = set(EXPECTED_DOWNLOAD_ROUTES.values())
    assert _openapi_download_operations() == expected_routes
    assert set(DOWNLOAD_ENDPOINTS) == set(EXPECTED_DOWNLOAD_ROUTES)
