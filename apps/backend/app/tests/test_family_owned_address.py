"""Decision 031 — family-owned household address invariants."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import event, inspect, text
from sqlmodel import Session, create_engine, select

from app.core.sqlite import configure_sqlite_connection, engine_connect_args
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family, FamilySangat
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierType
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat, SangatAddress, SangatStatus
from app.models.sevadar import Sevadar
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.tests.conftest import _run_migrations, insert_historical_centre

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _make_centre(session: Session, code: str = "MEL") -> Centre:
    columns = {column["name"] for column in inspect(session.connection()).get_columns("centre")}
    if "topology_version" not in columns:
        return insert_historical_centre(session, name=f"Centre {code}", code=code, state="VIC")
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    if inspect(session.connection()).has_table("database_centre"):
        setting = session.exec(select(DatabaseCentre)).first()
        if setting is None:
            session.add(DatabaseCentre(centre_id=centre.id))
            session.commit()
    return centre


def _make_user(session: Session, username: str = "family-admin") -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, centre_id: str) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def _add_current_phone_tree_column(engine) -> None:
    """Keep historical migration fixtures usable with current SQLModel metadata."""
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE family ADD COLUMN phone_tree_file_id VARCHAR(36)"))


def _make_sangat(session: Session, centre_id: str, first_name: str = "Orphan") -> Sangat:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    return sangat


def test_create_sangat_requires_family_choice(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    missing = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "NoFamily",
            "last_name": "Kaur",
            "gender": "FEMALE",
        },
    )
    assert missing.status_code == 422, missing.text

    both = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Both",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family_id": "00000000-0000-7000-8000-000000000001",
            "family": {"suburb": "Carlton"},
        },
    )
    assert both.status_code == 422, both.text

    null_choice = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "NullFamily",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family_id": "00000000-0000-7000-8000-000000000002",
            "family": None,
        },
    )
    assert null_choice.status_code == 422, null_choice.text

    blank_suburb = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "BlankSuburb",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family": {"suburb": "   "},
        },
    )
    assert blank_suburb.status_code == 422, blank_suburb.text


def test_create_sangat_with_inline_family_sets_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    created = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Inline",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton", "state": "VIC", "postcode": "3053"},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["suburb"] == "Carlton"
    assert body["family_id"]
    link = session.exec(select(FamilySangat).where(FamilySangat.sangat_id == body["id"])).one()
    family = session.get(Family, link.family_id)
    assert family is not None
    assert family.suburb == "Carlton"
    assert family.postcode == "3053"


def test_create_sangat_joins_existing_family(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Preston", state="VIC", postcode="3072")
    session.add(family)
    session.commit()
    session.refresh(family)

    created = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Joiner",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family_id": family.id,
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["family_id"] == family.id
    assert body["suburb"] == "Preston"
    family_list = authz_client.get(f"{API}/families", params={"centre_id": centre.id})
    assert family_list.status_code == 200, family_list.text
    listed = next(item for item in family_list.json() if item["id"] == family.id)
    assert listed["human_ref"].startswith("FAM-")
    assert listed["sangats"][0]["human_ref"].startswith("SGT-")
    assert listed["state"] == "VIC"
    assert listed["postcode"] == "3072"
    alias = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "family",
            ExternalIdentifierAlias.entity_uuid == family.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id.startswith("FAM-")


def test_family_search_matches_active_member_name(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SEARCH")
    user = _make_user(session, "family-search")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Preston", state="VIC")
    member = _make_sangat(session, centre.id, "Asha")
    member.last_name = "Singh"
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=member.id))
    false_match_family = Family(centre_id=centre.id, suburb="Carlton", state="VIC")
    false_match_a = _make_sangat(session, centre.id, "Asha")
    false_match_a.last_name = "Khan"
    false_match_b = _make_sangat(session, centre.id, "Other")
    false_match_b.last_name = "Singh"
    session.add(false_match_family)
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=false_match_family.id, sangat_id=false_match_a.id),
            FamilySangat(family_id=false_match_family.id, sangat_id=false_match_b.id),
        ]
    )
    deleted_member = _make_sangat(session, centre.id, "Hidden")
    deleted_member.last_name = "Singh"
    deleted_member.status = SangatStatus.INACTIVE
    session.add(FamilySangat(family_id=family.id, sangat_id=deleted_member.id))
    foreign_centre = _make_centre(session, "FOREIGN")
    foreign_member = _make_sangat(session, foreign_centre.id, "Foreign")
    session.add(FamilySangat(family_id=family.id, sangat_id=foreign_member.id))
    session.commit()

    response = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "Asha Singh"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["id"] for item in body] == [family.id]
    assert body[0]["sangats"][0]["first_name"] == "Asha"
    assert [member["first_name"] for member in body[0]["sangats"]] == ["Asha"]

    no_match = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "Not A Member"},
    )
    assert no_match.status_code == 200
    assert no_match.json() == []

    foreign_match = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "Foreign"},
    )
    assert foreign_match.status_code == 200
    assert foreign_match.json() == []


def test_detail_suburb_comes_from_family_not_person_address(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sangat = _make_sangat(session, centre.id, "Display")
    family = Family(centre_id=centre.id, suburb="FamilySuburb")
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id))
    session.add(
        SangatAddress(
            sangat_id=sangat.id,
            suburb="PersonSuburb",
            is_primary=True,
        )
    )
    session.commit()

    detail = authz_client.get(f"{API}/sangat/{sangat.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["suburb"] == "FamilySuburb"


def test_deleted_family_members_are_not_rostered(authz_client, session: Session) -> None:
    centre = _make_centre(session, "BNE")
    user = _make_user(session, "family-roster")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    active = _make_sangat(session, centre.id, "Visible")
    deleted = _make_sangat(session, centre.id, "Hidden")
    deleted.status = SangatStatus.INACTIVE
    family = Family(centre_id=centre.id, suburb="Roster")
    session.add(family)
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=active.id),
            FamilySangat(family_id=family.id, sangat_id=deleted.id),
        ]
    )
    session.commit()

    authz_client.set_user(user)
    listed = authz_client.get(f"{API}/families", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    roster = next(row for row in listed.json() if row["id"] == family.id)
    assert [member["id"] for member in roster["sangats"]] == [active.id]


def test_family_roster_includes_sevadar_link_and_mobile(authz_client, session: Session) -> None:
    from app.models.sevadar import Sevadar, SevadarStatus

    centre = _make_centre(session, "SVL")
    user = _make_user(session, "family-sevadar-link")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sevadar_person = _make_sangat(session, centre.id, "Seva")
    sevadar_person.mobile = "0491570006"
    sangat_only = _make_sangat(session, centre.id, "Sangat")
    sangat_only.mobile = "0491570007"
    session.add_all([sevadar_person, sangat_only])
    session.flush()
    sevadar = Sevadar(sangat_id=sevadar_person.id, status=SevadarStatus.ACTIVE)
    family = Family(centre_id=centre.id, suburb="Linkville")
    session.add_all([sevadar, family])
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=sevadar_person.id),
            FamilySangat(family_id=family.id, sangat_id=sangat_only.id),
        ]
    )
    session.commit()

    listed = authz_client.get(f"{API}/families", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    roster = next(row for row in listed.json() if row["id"] == family.id)
    by_id = {member["id"]: member for member in roster["sangats"]}
    assert by_id[sevadar_person.id]["is_sevadar"] is True
    assert by_id[sevadar_person.id]["sevadar_id"] == sevadar.id
    assert by_id[sevadar_person.id]["mobile"] == "0491570006"
    assert by_id[sangat_only.id]["is_sevadar"] is False
    assert by_id[sangat_only.id]["sevadar_id"] is None
    assert by_id[sangat_only.id]["mobile"] == "0491570007"


def test_assign_family_join_or_create_with_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sangat = _make_sangat(session, centre.id, "Mover")
    existing = Family(centre_id=centre.id, suburb="Existing")
    session.add(existing)
    session.commit()
    session.refresh(existing)

    empty = authz_client.post(f"{API}/sangat/{sangat.id}/family", json={})
    assert empty.status_code == 422, empty.text

    conflicting_metadata = authz_client.post(
        f"{API}/sangat/{sangat.id}/family",
        json={"family_id": existing.id, "state": "VIC"},
    )
    assert conflicting_metadata.status_code == 422, conflicting_metadata.text

    created = authz_client.post(
        f"{API}/sangat/{sangat.id}/family",
        json={"suburb": "Newtown"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["suburb"] == "Newtown"
    first_family_id = created.json()["family_id"]

    joined = authz_client.post(
        f"{API}/sangat/{sangat.id}/family",
        json={"family_id": existing.id},
    )
    assert joined.status_code == 200, joined.text
    assert joined.json()["family_id"] == existing.id
    assert joined.json()["suburb"] == "Existing"
    alias = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "family",
            ExternalIdentifierAlias.entity_uuid == existing.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id.startswith("FAM-")
    assert (
        session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat.id))
        .one()
        .family_id
        == existing.id
    )
    assert first_family_id != existing.id


def test_sevadar_register_creates_family_from_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    missing = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "NoSuburb",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "status": "Active",
        },
    )
    assert missing.status_code == 422, missing.text

    created = authz_client.post(
        f"{API}/sevadars/register",
        json={
            "centre_id": centre.id,
            "first_name": "WithSuburb",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "status": "Pipeline",
            "suburb": "Brunswick",
        },
    )
    assert created.status_code == 201, created.text
    profile = authz_client.get(f"{API}/sevadars/{created.json()['id']}")
    assert profile.status_code == 200, profile.text
    assert profile.json()["suburb"] == "Brunswick"
    sangat_id = profile.json()["sangat_id"]
    link = session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat_id)).one()
    assert session.get(Family, link.family_id).suburb == "Brunswick"


def test_family_migration_uses_one_address_row(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'family-address.db'}"
    _run_migrations(db_url, "0063_user_mfa_throttle")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    _add_current_phone_tree_column(engine)

    with Session(engine) as session:
        centre = _make_centre(session, "MIG")

        orphan = _make_sangat(session, centre.id, "MigrationOrphan")
        session.add_all(
            [
                SangatAddress(
                    sangat_id=orphan.id,
                    suburb="   ",
                    state="VIC",
                    postcode="3000",
                    created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                    updated_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                ),
                SangatAddress(
                    sangat_id=orphan.id,
                    suburb="Second suburb",
                    state="NSW",
                    postcode="2000",
                    created_at=datetime(2020, 1, 2, tzinfo=timezone.utc),
                    updated_at=datetime(2020, 1, 2, tzinfo=timezone.utc),
                ),
            ]
        )

        existing_family = Family(centre_id=centre.id, suburb="Existing", state=None, postcode=None)
        existing_member = _make_sangat(session, centre.id, "ExistingMember")
        existing_member_later = _make_sangat(session, centre.id, "ExistingMemberLater")
        session.add(existing_family)
        session.flush()
        session.add(FamilySangat(family_id=existing_family.id, sangat_id=existing_member.id))
        session.add(FamilySangat(family_id=existing_family.id, sangat_id=existing_member_later.id))
        session.add(
            SangatAddress(
                sangat_id=existing_member.id,
                suburb="Existing suburb",
                state="VIC",
                postcode="3053",
                created_at=datetime(2020, 1, 3, tzinfo=timezone.utc),
                updated_at=datetime(2020, 1, 3, tzinfo=timezone.utc),
                is_primary=True,
            )
        )
        session.add(
            SangatAddress(
                sangat_id=existing_member_later.id,
                suburb="Later suburb",
                state="NSW",
                postcode="2000",
                created_at=datetime(2020, 1, 4, tzinfo=timezone.utc),
                updated_at=datetime(2020, 1, 4, tzinfo=timezone.utc),
                is_primary=True,
            )
        )
        session.commit()
        existing_family_id = existing_family.id
        orphan_id = orphan.id
    engine.dispose()

    _run_migrations(db_url, "0064_family_owned_address")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        orphan_family_link = session.exec(
            select(FamilySangat).where(FamilySangat.sangat_id == orphan_id)
        ).one()
        orphan_family = session.get(Family, orphan_family_link.family_id)
        assert orphan_family is not None
        assert (orphan_family.suburb, orphan_family.state, orphan_family.postcode) == (
            None,
            "VIC",
            "3000",
        )

        existing = session.get(Family, existing_family_id)
        assert existing is not None
        assert (existing.state, existing.postcode) == ("VIC", "3053")
        alias = session.exec(
            select(ExternalIdentifierAlias).where(
                ExternalIdentifierAlias.entity_type == "family",
                ExternalIdentifierAlias.entity_uuid == orphan_family.id,
                ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            )
        ).one()
        assert alias.external_id.startswith("FAM-")
    engine.dispose()


def test_family_followup_ignores_deleted_member_address(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'family-deleted-address.db'}"
    _run_migrations(db_url, "0063_user_mfa_throttle")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    _add_current_phone_tree_column(engine)

    with Session(engine) as session:
        centre = _make_centre(session, "DEL")
        deleted = _make_sangat(session, centre.id, "Deleted")
        active = _make_sangat(session, centre.id, "Active")
        session.execute(
            text("UPDATE sangat SET deleted_at = :deleted_at WHERE id = :id"),
            {"deleted_at": datetime(2020, 1, 1, tzinfo=timezone.utc), "id": deleted.id},
        )
        family = Family(centre_id=centre.id, suburb=None, state=None, postcode=None)
        session.add(family)
        session.flush()
        session.add_all(
            [
                FamilySangat(family_id=family.id, sangat_id=deleted.id),
                FamilySangat(family_id=family.id, sangat_id=active.id),
                SangatAddress(
                    sangat_id=deleted.id,
                    suburb="Deleted suburb",
                    state="NSW",
                    postcode="2000",
                    is_primary=True,
                    created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                    updated_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                ),
                SangatAddress(
                    sangat_id=active.id,
                    suburb="Active suburb",
                    state="VIC",
                    postcode="3000",
                    is_primary=True,
                    created_at=datetime(2020, 1, 2, tzinfo=timezone.utc),
                    updated_at=datetime(2020, 1, 2, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()
        family_id = family.id
    engine.dispose()

    _run_migrations(db_url)
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    with Session(engine) as session:
        repaired = session.get(Family, family_id)
        assert repaired is not None
        assert (repaired.suburb, repaired.state, repaired.postcode) == (
            "Active suburb",
            "VIC",
            "3000",
        )
    engine.dispose()


def test_sangat_list_suburb_filter_is_case_insensitive_contains(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "SUBF")
    user = _make_user(session, "suburb-filter")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    hobart = _make_sangat(session, centre.id, "HobartPerson")
    hills = _make_sangat(session, centre.id, "HillsPerson")
    other = _make_sangat(session, centre.id, "OtherPerson")
    fam_hobart = Family(centre_id=centre.id, suburb="Hobart", state="TAS")
    fam_hills = Family(centre_id=centre.id, suburb="Beaumont Hills", state="NSW")
    fam_other = Family(centre_id=centre.id, suburb="Carlton", state="VIC")
    session.add_all([fam_hobart, fam_hills, fam_other])
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=fam_hobart.id, sangat_id=hobart.id),
            FamilySangat(family_id=fam_hills.id, sangat_id=hills.id),
            FamilySangat(family_id=fam_other.id, sangat_id=other.id),
        ]
    )
    session.commit()

    partial = authz_client.get(
        f"{API}/sangat",
        params={"centre_id": centre.id, "suburb": "hob"},
    )
    assert partial.status_code == 200, partial.text
    assert {item["first_name"] for item in partial.json()["items"]} == {"HobartPerson"}

    contains = authz_client.get(
        f"{API}/sangat",
        params={"centre_id": centre.id, "suburb": "BEAUMONT"},
    )
    assert contains.status_code == 200, contains.text
    assert {item["first_name"] for item in contains.json()["items"]} == {"HillsPerson"}


def test_list_family_suburbs_returns_distinct_centre_values(authz_client, session: Session) -> None:
    centre = _make_centre(session, "SUBS")
    other = _make_centre(session, "OTHR")
    user = _make_user(session, "suburb-list")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    session.add_all(
        [
            Family(centre_id=centre.id, suburb="Hobart", state="TAS"),
            Family(centre_id=centre.id, suburb="Beaumont Hills", state="NSW"),
            Family(centre_id=centre.id, suburb="Hobart", state="TAS"),
            Family(centre_id=centre.id, suburb="  ", state="VIC"),
            Family(centre_id=other.id, suburb="Elsewhere", state="NSW"),
        ]
    )
    session.commit()

    response = authz_client.get(
        f"{API}/families/suburbs",
        params={"centre_id": centre.id},
    )
    assert response.status_code == 200, response.text
    assert response.json() == ["Beaumont Hills", "Hobart"]


def test_create_sangat_rejects_duplicate_name_and_mobile(authz_client, session: Session) -> None:
    centre = _make_centre(session, "DUP1")
    user = _make_user(session, "dup-admin")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    first = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Sumant",
            "gender": "FEMALE",
            "last_name": "Rana",
            "mobile": "0400 111 222",
            "family": {"suburb": "Carlton"},
        },
    )
    assert first.status_code == 201, first.text

    duplicate = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "sumant",
            "gender": "FEMALE",
            "last_name": "RANA",
            "mobile": "0400111222",
            "family": {"suburb": "Beaumont Hills"},
        },
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"]["code"] == "DUPLICATE_REVIEW_REQUIRED"


def test_create_sangat_redacts_cross_centre_duplicate_details(
    authz_client, session: Session
) -> None:
    centre = _make_centre(session, "LOCAL")
    other = _make_centre(session, "OTHER")
    user = _make_user(session, "local-admin")
    _assign(session, user, centre.id)
    candidate = Sangat(
        centre_id=other.id,
        first_name="Cross",
        last_name="Centre",
        mobile="0400 111 222",
        gender=GenderEnum.FEMALE,
    )
    session.add(candidate)
    session.commit()
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Cross",
            "gender": "FEMALE",
            "last_name": "Centre",
            "mobile": "0400111222",
            "family": {"suburb": "Carlton"},
        },
    )

    assert response.status_code == 409, response.text
    payload = next(
        item
        for item in response.json()["detail"]["candidates"]
        if item["candidate_id"] == candidate.id
    )
    assert payload["centre_id"] == other.id
    assert payload["first_name"] is None
    assert payload["last_name"] is None
    assert payload["mobile"] is None
    assert payload["emergency_contacts"] == []


def test_family_search_matches_suburb_case_insensitively(authz_client, session: Session) -> None:
    centre = _make_centre(session, "FSRC")
    user = _make_user(session, "family-search-suburb")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Beaumont Hills", state="NSW")
    member = _make_sangat(session, centre.id, "Asha")
    member.last_name = "Singh"
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=member.id))
    other = Family(centre_id=centre.id, suburb="Hobart", state="TAS")
    session.add(other)
    session.commit()

    response = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "beaumont"},
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == [family.id]


def test_family_search_matches_member_mobile(authz_client, session: Session) -> None:
    centre = _make_centre(session, "FMOB")
    user = _make_user(session, "family-search-mobile")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Preston", state="VIC")
    member = _make_sangat(session, centre.id, "Asha")
    member.last_name = "Singh"
    member.mobile = "0400 111 222"
    other_family = Family(centre_id=centre.id, suburb="Carlton", state="VIC")
    other_member = _make_sangat(session, centre.id, "Other")
    other_member.last_name = "Person"
    other_member.mobile = "0499 888 777"
    session.add_all([family, other_family])
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=member.id),
            FamilySangat(family_id=other_family.id, sangat_id=other_member.id),
        ]
    )
    session.commit()

    response = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "0400111222"},
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == [family.id]


def test_family_search_matches_member_alt_phone(authz_client, session: Session) -> None:
    centre = _make_centre(session, "FALT")
    user = _make_user(session, "family-search-alt-phone")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    family = Family(centre_id=centre.id, suburb="Preston", state="VIC")
    member = _make_sangat(session, centre.id, "Asha")
    member.last_name = "Singh"
    member.alt_phone = "0433 987 654"
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=member.id))
    session.commit()

    response = authz_client.get(
        f"{API}/families",
        params={"centre_id": centre.id, "search": "0433987654"},
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == [family.id]


def test_patch_sangat_updates_linked_family_suburb(authz_client, session: Session) -> None:
    centre = _make_centre(session, "PSUB")
    user = _make_user(session, "sangat-suburb-patch")
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    member_a = _make_sangat(session, centre.id, "Asha")
    member_a.last_name = "Singh"
    member_b = _make_sangat(session, centre.id, "Ravi")
    member_b.last_name = "Singh"
    family = Family(centre_id=centre.id, suburb="Preston", state="VIC")
    session.add(family)
    session.flush()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=member_a.id),
            FamilySangat(family_id=family.id, sangat_id=member_b.id),
        ]
    )
    session.commit()

    response = authz_client.patch(
        f"{API}/sangat/{member_a.id}",
        json={"suburb": "Reservoir"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["suburb"] == "Reservoir"
    assert response.json()["family_id"] == family.id
    assert session.get(Family, family.id).suburb == "Reservoir"

    detail_b = authz_client.get(f"{API}/sangat/{member_b.id}")
    assert detail_b.status_code == 200, detail_b.text
    assert detail_b.json()["suburb"] == "Reservoir"


def test_patch_sangat_moves_centre_and_keeps_the_reference(authz_client, session: Session) -> None:
    """A sangat person can be moved to another centre in this database.

    The human reference is namespaced by the database's owning centre, not by
    the person's, so it must not change: every reference this deployment issues
    belongs to its own namespace, and reissuing one in another centre's
    namespace would collide with that centre's own database.
    """
    origin = _make_centre(session, "MVFR")
    destination = _make_centre(session, "MVTO")
    user = _make_user(session, "sangat-centre-move")
    _assign(session, user, origin.id)
    _assign(session, user, destination.id)
    authz_client.set_user(user)

    member = _make_sangat(session, origin.id, "Mover")
    member.last_name = "Singh"
    session.commit()

    before = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_uuid == member.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            ExternalIdentifierAlias.valid_to.is_(None),
        )
    ).all()

    response = authz_client.patch(
        f"{API}/sangat/{member.id}",
        json={"centre_id": destination.id},
    )

    assert response.status_code == 200, response.text
    assert response.json()["centre_id"] == destination.id

    moved = session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": member.id}
    ).first()
    assert moved is not None and moved[0] == destination.id

    after = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_uuid == member.id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
            ExternalIdentifierAlias.valid_to.is_(None),
        )
    ).all()
    assert [a.external_id for a in after] == [a.external_id for a in before]


def test_patch_sangat_rejects_a_centre_the_user_cannot_reach(
    authz_client, session: Session
) -> None:
    """Moving a person must not become a way to push records out of reach."""
    origin = _make_centre(session, "MVOK")
    forbidden = _make_centre(session, "MVNO")
    user = _make_user(session, "sangat-centre-denied")
    _assign(session, user, origin.id)
    authz_client.set_user(user)

    member = _make_sangat(session, origin.id, "Stay")
    member.last_name = "Singh"
    session.commit()

    response = authz_client.patch(
        f"{API}/sangat/{member.id}",
        json={"centre_id": forbidden.id},
    )

    assert response.status_code == 403, response.text
    moved = session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": member.id}
    ).first()
    assert moved is not None and moved[0] == origin.id


def test_patch_sangat_rejects_a_move_that_duplicates_someone(
    authz_client, session: Session
) -> None:
    """A move must be checked against the destination, not the origin.

    The duplicate guard previously ran only when a name or mobile changed, and
    compared against the centre the person was leaving, so moving someone into
    a centre that already held them created a duplicate silently.
    """
    origin = _make_centre(session, "DPFR")
    destination = _make_centre(session, "DPTO")
    user = _make_user(session, "sangat-centre-dupe")
    _assign(session, user, origin.id)
    _assign(session, user, destination.id)
    authz_client.set_user(user)

    mover = _make_sangat(session, origin.id, "Twin")
    mover.last_name = "Singh"
    mover.mobile = "0400111222"
    twin = _make_sangat(session, destination.id, "Twin")
    twin.last_name = "Singh"
    twin.mobile = "0400111222"
    session.commit()

    response = authz_client.patch(
        f"{API}/sangat/{mover.id}",
        json={"centre_id": destination.id},
    )

    assert response.status_code == 409, response.text
    stayed = session.execute(
        text("SELECT centre_id FROM sangat WHERE id = :sid"), {"sid": mover.id}
    ).first()
    assert stayed is not None and stayed[0] == origin.id


def _family_of(session: Session, sangat_id: str) -> Family | None:
    link = session.exec(select(FamilySangat).where(FamilySangat.sangat_id == sangat_id)).first()
    return session.get(Family, link.family_id) if link else None


def test_centre_move_takes_the_family_when_the_person_is_its_only_member(
    authz_client, session: Session
) -> None:
    """A lone household moves with its member.

    Spec 03 requires family and member centre consistency at each membership
    write, so a move must not leave the pair straddling two centres.
    """
    origin = _make_centre(session, "FMV1")
    destination = _make_centre(session, "FMV2")
    user = _make_user(session, "family-move-sole")
    _assign(session, user, origin.id)
    _assign(session, user, destination.id)
    authz_client.set_user(user)

    member = _make_sangat(session, origin.id, "Solo")
    family = Family(centre_id=origin.id, suburb="Carlton", state="VIC")
    session.add(family)
    session.commit()
    session.add(FamilySangat(family_id=family.id, sangat_id=member.id))
    session.commit()
    family_id = family.id

    response = authz_client.patch(
        f"{API}/sangat/{member.id}",
        json={"centre_id": destination.id},
    )
    assert response.status_code == 200, response.text

    session.expire_all()
    moved_family = _family_of(session, member.id)
    assert moved_family is not None, "the sole member must keep their household"
    assert moved_family.id == family_id
    assert moved_family.centre_id == destination.id


def test_centre_move_rehouses_a_person_who_shares_their_family(
    authz_client, session: Session
) -> None:
    """A shared household stays put and the mover gets one of their own.

    The household belongs to the people left behind, so it cannot follow one
    member. Decision 031 forbids leaving anyone with no family, so the mover is
    minted a one-person household carrying the same address.
    """
    origin = _make_centre(session, "FMV3")
    destination = _make_centre(session, "FMV4")
    user = _make_user(session, "family-move-shared")
    _assign(session, user, origin.id)
    _assign(session, user, destination.id)
    authz_client.set_user(user)

    mover = _make_sangat(session, origin.id, "Mover")
    stayer = _make_sangat(session, origin.id, "Stayer")
    family = Family(centre_id=origin.id, suburb="Carlton", state="VIC")
    session.add(family)
    session.commit()
    session.add_all(
        [
            FamilySangat(family_id=family.id, sangat_id=mover.id),
            FamilySangat(family_id=family.id, sangat_id=stayer.id),
        ]
    )
    session.commit()
    family_id = family.id

    response = authz_client.patch(
        f"{API}/sangat/{mover.id}",
        json={"centre_id": destination.id},
    )
    assert response.status_code == 200, response.text

    session.expire_all()
    rehoused = _family_of(session, mover.id)
    assert rehoused is not None, "Decision 031 forbids leaving a person with no family"
    assert rehoused.id != family_id, "the shared household must not follow one member"
    assert rehoused.centre_id == destination.id
    assert rehoused.suburb == "Carlton"

    remaining = session.get(Family, family_id)
    assert remaining is not None and remaining.centre_id == origin.id
    still_linked = _family_of(session, stayer.id)
    assert still_linked is not None and still_linked.id == family_id


def test_sevadar_detail_postcode_comes_from_family(authz_client, session: Session) -> None:
    centre = _make_centre(session)
    user = _make_user(session)
    _assign(session, user, centre.id)
    authz_client.set_user(user)

    sangat = _make_sangat(session, centre.id, "Postcode")
    family = Family(centre_id=centre.id, suburb="Glenroy", state="VIC", postcode="3046")
    session.add(family)
    session.flush()
    session.add(FamilySangat(family_id=family.id, sangat_id=sangat.id))
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()

    detail = authz_client.get(f"{API}/sevadars/{sevadar.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["suburb"] == "Glenroy"
    assert detail.json()["postcode"] == "3046"
