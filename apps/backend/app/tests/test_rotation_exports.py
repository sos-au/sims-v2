"""Public identifier coverage for rotation workbook downloads."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.identifier_alias import IdentifierType
from app.models.role_enum import Role
from app.models.rotation import ProposalAction, RotationCycle, RotationProposal
from app.models.sangat import Sangat
from app.models.seva_area import EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.identifiers import create_external_alias
from app.tests.export_assertions import assert_no_uuid_in_download

API = "/api/v1"
pytestmark = pytest.mark.unit


def _make_export_fixture(session: Session) -> tuple[RotationCycle, str, str]:
    centre = Centre(name="Public Rotation Centre", code="PRC", state="VIC")
    session.add(centre)
    session.flush()

    event_type = EventType(code="ROT-PUBLIC", name="Public rotation")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Sunday Seva",
        code="ROT.PUBLIC.CATEGORY",
        depth=0,
    )
    session.add(event_type)
    session.flush()
    category.event_type_id = event_type.id
    session.add(category)
    session.flush()
    current_area = SevaArea(
        parent_id=category.id,
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Kitchen",
        code="ROT.PUBLIC.KITCHEN",
        depth=1,
    )
    proposed_area = SevaArea(
        parent_id=category.id,
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Garden",
        code="ROT.PUBLIC.GARDEN",
        depth=1,
    )
    session.add_all([current_area, proposed_area])
    session.flush()

    cycle = RotationCycle(
        centre_id=centre.id,
        category_area_id=category.id,
        name="Public rotation cycle",
        cycle_year=2026,
    )
    sangat = Sangat(
        centre_id=centre.id,
        title="Ms",
        first_name="Asha",
        last_name="Singh",
        status="ACTIVE",
    )
    session.add_all([cycle, sangat])
    session.flush()
    sevadar = Sevadar(
        sangat_id=sangat.id,
        simsv1_sevadar_id=314,
        status=SevadarStatus.ACTIVE,
    )
    session.add(sevadar)
    session.flush()
    create_external_alias(
        session,
        source_system="sims",
        namespace="SVD-PRC",
        valid_from=datetime(2020, 1, 1, tzinfo=UTC),
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sevadar",
        external_id="SVD-PRC-000314",
        site_scope=centre.id,
        entity_uuid=sevadar.id,
    )
    proposal = RotationProposal(
        rotation_cycle_id=cycle.id,
        sangat_id=sangat.id,
        current_seva_area_id=current_area.id,
        proposed_seva_area_id=proposed_area.id,
        action=ProposalAction.ROTATE,
    )
    session.add(proposal)
    user = User(username="rotation.exporter", email="rotation.exporter@sims.org.au")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None))
    session.commit()
    return cycle, user.id, centre.id


def _download(client, url: str):
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert_no_uuid_in_download(response)
    return response


def test_rotation_downloads_use_public_references_and_area_names(
    authz_client, session: Session
) -> None:
    cycle, user_id, _centre_id = _make_export_fixture(session)
    user = session.get(User, user_id)
    authz_client.set_user(user)

    feedback = _download(authz_client, f"{API}/rotation/cycles/{cycle.id}/feedback-form")
    import openpyxl

    feedback_book = openpyxl.load_workbook(
        BytesIO(feedback.content), read_only=True, data_only=True
    )
    feedback_values = [
        value for row in feedback_book.active.iter_rows(values_only=True) for value in row
    ]
    assert "Asha" in feedback_values

    assert "SVD-PRC-000314" in feedback_values

    final = _download(authz_client, f"{API}/rotation/cycles/{cycle.id}/final-rotations")
    final_book = openpyxl.load_workbook(BytesIO(final.content), read_only=True, data_only=True)
    final_values = [
        value
        for sheet in final_book.worksheets
        for row in sheet.iter_rows(values_only=True)
        for value in row
    ]
    assert "Kitchen" in final_values
    assert "Garden" in final_values

    archive = _download(authz_client, f"{API}/rotation/cycles/{cycle.id}/final-rotations/zip")
    with ZipFile(BytesIO(archive.content)) as zipped:
        assert any(name.endswith(".xlsx") for name in zipped.namelist())
        for name in zipped.namelist():
            workbook = openpyxl.load_workbook(
                BytesIO(zipped.read(name)), read_only=True, data_only=True
            )
            values = [
                value
                for sheet in workbook.worksheets
                for row in sheet.iter_rows(values_only=True)
                for value in row
            ]
            assert "Kitchen" in values
            assert "Garden" in values


def test_feedback_unavailable_reference_round_trips_by_name(authz_client, session: Session) -> None:
    cycle, user_id, centre_id = _make_export_fixture(session)
    kitchen = session.exec(
        select(SevaArea).where(
            SevaArea.parent_centre_id == centre_id,
            SevaArea.name == "Kitchen",
        )
    ).one()
    sangat = Sangat(
        centre_id=centre_id,
        title="Mr",
        first_name="No",
        last_name="Reference",
        status="ACTIVE",
    )
    session.add(sangat)
    session.flush()
    session.add(
        Sevadar(
            sangat_id=sangat.id,
            status=SevadarStatus.ACTIVE,
        )
    )
    session.add(
        RotationProposal(
            rotation_cycle_id=cycle.id,
            sangat_id=sangat.id,
            current_seva_area_id=kitchen.id,
            action=ProposalAction.KEEP,
        )
    )
    session.commit()

    user = session.get(User, user_id)
    authz_client.set_user(user)
    feedback = _download(authz_client, f"{API}/rotation/cycles/{cycle.id}/feedback-form")

    import openpyxl

    workbook = openpyxl.load_workbook(BytesIO(feedback.content))
    worksheet = workbook.active
    values = [value for row in worksheet.iter_rows(values_only=True) for value in row]
    assert "Unavailable" in values
    assert "—" not in values

    target_row = next(row[0].row for row in worksheet.iter_rows(min_row=5) if row[2].value == "No")
    worksheet.cell(row=target_row, column=6, value=5)
    upload = BytesIO()
    workbook.save(upload)
    upload.seek(0)
    response = authz_client.post(
        f"{API}/rotation/cycles/{cycle.id}/feedback/upload",
        files={
            "file": (
                "feedback.xlsx",
                upload,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["matched"] == 1
