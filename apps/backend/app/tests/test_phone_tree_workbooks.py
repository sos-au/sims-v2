from io import BytesIO
from zipfile import ZipFile

import msoffcrypto
import pytest
from fastapi import UploadFile
from openpyxl import load_workbook
from sqlmodel import Session, select

from app.api.routes.phone_tree import (
    create_campaign,
    delete_campaign,
    generate_campaign_files,
    list_campaign_assignments,
    upload_completed_files,
)
from app.models.centre import Centre
from app.models.family import Family, FamilySangat
from app.models.phone_tree import (
    PhoneTreeAssignment,
    PhoneTreeCaller,
    PhoneTreeCallerInput,
    PhoneTreeCampaign,
    PhoneTreeCampaignCreate,
    PhoneTreeSourceFilters,
    PhoneTreeTeam,
    PhoneTreeTeamInput,
)
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import get_effective_access
from app.services.phone_tree import (
    _encrypt_xlsx,
    build_campaign_zip,
    decrypt_password,
    distribute_participants,
    encrypt_password,
    parse_returned_workbook,
    select_participants,
)

pytestmark = pytest.mark.unit


def _campaign_rows():
    campaign = PhoneTreeCampaign(id="campaign-1", centre_id="centre-1", name="Tour calls")
    team = PhoneTreeTeam(
        id="team-1",
        campaign_id=campaign.id,
        name="Team 1",
        team_leader_name="Team Leader",
        position=1,
    )
    caller = PhoneTreeCaller(
        id="caller-1",
        team_id=team.id,
        name="Caller One",
        position=1,
        file_name="T01C01_Team_Leader_Caller_One.xlsx",
        password_ciphertext=encrypt_password("CallerPassword123"),
    )
    assignment = PhoneTreeAssignment(
        id="assignment-1",
        campaign_id=campaign.id,
        team_id=team.id,
        caller_id=caller.id,
        sangat_id="sangat-1",
        list_order=1,
        first_name="Aman",
        last_name="Singh",
        mobile="0400000000",
        suburb="Melbourne",
    )
    return campaign, team, caller, assignment


def test_campaign_zip_contains_encrypted_caller_and_two_master_workbooks() -> None:
    campaign, team, caller, assignment = _campaign_rows()

    package = build_campaign_zip(campaign, [(caller, team)], [assignment])

    with ZipFile(BytesIO(package)) as archive:
        assert set(archive.namelist()) == {
            "Caller Files/T01C01_Team_Leader_Caller_One.xlsx",
            "Master Calling Allocation.xlsx",
            "Password Master.xlsx",
        }
        caller_file = archive.read("Caller Files/T01C01_Team_Leader_Caller_One.xlsx")
        with pytest.raises(Exception):
            load_workbook(BytesIO(caller_file))

        parsed = parse_returned_workbook(
            caller_file, [decrypt_password(caller.password_ciphertext)]
        )
        assert parsed["metadata"]["campaign_id"] == campaign.id
        assert parsed["metadata"]["caller_id"] == caller.id
        assert parsed["rows"] == [
            {
                "assignment_id": assignment.id,
                "phone_call_status": None,
                "management_response_required": None,
                "language_callback_required": None,
                "additional_comments": None,
            }
        ]

        allocation = load_workbook(
            BytesIO(archive.read("Master Calling Allocation.xlsx")), data_only=True
        )["Master Calling Allocation"]
        assert allocation["B2"].value == "Aman"
        assert allocation["G2"].value == "Team Leader"
        assert allocation["H2"].value == "Caller One"
        assert allocation["I2"].value == caller.file_name

        passwords = load_workbook(BytesIO(archive.read("Password Master.xlsx")), data_only=True)[
            "Password Master"
        ]
        assert passwords["A2"].value == caller.file_name
        assert passwords["B2"].value == "CallerPassword123"


def test_caller_workbook_preserves_explicit_no_values() -> None:
    campaign, team, caller, assignment = _campaign_rows()
    assignment.management_response_required = False
    assignment.language_callback_required = False

    package = build_campaign_zip(campaign, [(caller, team)], [assignment])

    with ZipFile(BytesIO(package)) as archive:
        parsed = parse_returned_workbook(
            archive.read("Caller Files/T01C01_Team_Leader_Caller_One.xlsx"),
            [decrypt_password(caller.password_ciphertext)],
        )
    assert parsed["rows"][0]["management_response_required"] is False
    assert parsed["rows"][0]["language_callback_required"] is False


def test_distribution_is_even_and_remainder_goes_to_first_callers() -> None:
    campaign, team, caller_one, _assignment = _campaign_rows()
    caller_two = PhoneTreeCaller(
        id="caller-2",
        team_id=team.id,
        name="Caller Two",
        position=2,
        file_name="caller-two.xlsx",
        password_ciphertext=encrypt_password("CallerPassword456"),
    )
    people = [
        {
            "sangat_id": f"sangat-{index}",
            "first_name": f"Person {index}",
            "last_name": None,
            "mobile": None,
            "suburb": None,
        }
        for index in range(5)
    ]

    assignments = distribute_participants(
        people,
        [(caller_one, team), (caller_two, team)],
        campaign_id=campaign.id,
        actor_id="user-1",
    )

    assert [item.caller_id for item in assignments].count(caller_one.id) == 3
    assert [item.caller_id for item in assignments].count(caller_two.id) == 2
    assert [item.list_order for item in assignments if item.caller_id == caller_one.id] == [
        1,
        2,
        3,
    ]


def test_create_and_generate_campaign_from_sangat_filters(session: Session) -> None:
    centre = Centre(name="Phone Tree Centre", code="PTREE")
    user = User(username="phone-tree-admin")
    session.add_all([centre, user])
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    family = Family(centre_id=centre.id, suburb="Box Hill")
    session.add(family)
    session.flush()
    people = [
        Sangat(
            centre_id=centre.id,
            first_name="Aman",
            last_name="Singh",
            alt_phone="0499000001",
        ),
        Sangat(centre_id=centre.id, first_name="Bina", last_name="Kaur", mobile="0400000002"),
        Sangat(centre_id=centre.id, first_name="Chirag", last_name="Shah", mobile="0400000003"),
        Sangat(centre_id=centre.id, first_name="Deepa", last_name="Patel"),
    ]
    session.add_all(people)
    session.flush()
    session.add_all([FamilySangat(family_id=family.id, sangat_id=person.id) for person in people])
    session.commit()
    access = get_effective_access(session, user.id)

    contactable_people = select_participants(
        session,
        centre_id=centre.id,
        filters={"contactable": True},
    )
    missing_phone_people = select_participants(
        session,
        centre_id=centre.id,
        filters={"contactable": False},
    )
    assert {person["sangat_id"] for person in contactable_people} == {
        people[0].id,
        people[1].id,
        people[2].id,
    }
    assert [person["sangat_id"] for person in missing_phone_people] == [people[3].id]
    assert contactable_people[0]["mobile"] == "0499000001"
    one_per_family = select_participants(
        session,
        centre_id=centre.id,
        filters={"one_per_family": True},
        selected_ids=[people[0].id, people[2].id],
    )
    assert len(one_per_family) == 1

    detail = create_campaign(
        db=session,
        current_user=user,
        access=access,
        body=PhoneTreeCampaignCreate(
            centre_id=centre.id,
            name="Melbourne calls",
            sangat_ids=[people[0].id, people[2].id],
            source_filters=PhoneTreeSourceFilters(
                search="does not match selected people",
                filter="all",
            ),
            teams=[
                PhoneTreeTeamInput(
                    name="North",
                    team_leader_name="Leader",
                    callers=[
                        PhoneTreeCallerInput(name="Caller A"),
                        PhoneTreeCallerInput(name="Caller B"),
                    ],
                )
            ],
        ),
    )

    assert detail.participant_count == 2
    assert [caller.assigned_count for caller in detail.teams[0].callers] == [1, 1]
    assigned_aman = session.exec(
        select(PhoneTreeAssignment).where(
            PhoneTreeAssignment.campaign_id == detail.id,
            PhoneTreeAssignment.sangat_id == people[0].id,
        )
    ).one()
    assert assigned_aman.mobile == "0499000001"
    first_page = list_campaign_assignments(
        db=session,
        access=access,
        campaign_id=detail.id,
        search=None,
        limit=1,
        offset=0,
    )
    assert first_page.total == 2
    assert len(first_page.items) == 1
    searched = list_campaign_assignments(
        db=session,
        access=access,
        campaign_id=detail.id,
        search="chirag",
        limit=50,
        offset=0,
    )
    assert searched.total == 1
    assert searched.items[0].first_name == "Chirag"
    package = generate_campaign_files(
        db=session,
        current_user=user,
        access=access,
        campaign_id=detail.id,
    )
    with ZipFile(BytesIO(package.body)) as archive:
        caller_files = [name for name in archive.namelist() if name.startswith("Caller Files/")]
        assert len(caller_files) == 2
        first_content = archive.read(caller_files[0])

    first_caller = session.exec(
        select(PhoneTreeCaller).where(PhoneTreeCaller.file_name == caller_files[0].split("/")[-1])
    ).one()
    encrypted = msoffcrypto.OfficeFile(BytesIO(first_content))
    encrypted.load_key(password=decrypt_password(first_caller.password_ciphertext))
    clear = BytesIO()
    encrypted.decrypt(clear)
    clear.seek(0)
    workbook = load_workbook(clear)
    workbook["Calling List"]["J2"] = "Yes - Message Delivered Successfully"
    workbook["Calling List"]["K2"] = "No"
    workbook["Calling List"]["L2"] = "No"
    edited = BytesIO()
    workbook.save(edited)
    returned = _encrypt_xlsx(edited.getvalue(), decrypt_password(first_caller.password_ciphertext))

    result = upload_completed_files(
        db=session,
        current_user=user,
        access=access,
        campaign_id=detail.id,
        files=[UploadFile(file=BytesIO(returned), filename=first_caller.file_name)],
    )

    assert result.imported_rows == 1
    refreshed = session.exec(
        select(PhoneTreeAssignment)
        .where(PhoneTreeAssignment.caller_id == first_caller.id)
        .order_by(PhoneTreeAssignment.list_order)
    ).all()
    assert refreshed[0].phone_call_status == "Yes - Message Delivered Successfully"
    assert refreshed[0].management_response_required is False
    assert refreshed[0].language_callback_required is False

    deleted = delete_campaign(
        db=session,
        current_user=user,
        access=access,
        campaign_id=detail.id,
    )

    assert deleted == {"deleted": True}
    assert session.get(PhoneTreeCampaign, detail.id) is None
    assert (
        session.exec(
            select(PhoneTreeAssignment).where(PhoneTreeAssignment.campaign_id == detail.id)
        ).all()
        == []
    )
