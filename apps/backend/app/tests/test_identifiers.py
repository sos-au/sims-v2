"""Plan 15 Package 1 identifier allocation and resolution tests."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierNamespace, IdentifierType
from app.models.role_enum import Role
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.identifiers import (
    DatabaseCentreNotConfigured,
    IdentifierAliasConflict,
    IdentifierError,
    IdentifierLeaseConflict,
    acquire_writer_lease,
    allocate_human_reference,
    allocate_human_reference_for_request,
    create_external_alias,
    ensure_human_references,
    parse_human_reference,
    release_writer_lease,
    resolve_identifier,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]
API = "/api/v1"


def _make_centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _make_sangat(session: Session, centre_id: str, first_name: str = "Test") -> Sangat:
    sangat = Sangat(
        centre_id=centre_id, first_name=first_name, last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    return sangat


def _make_user(session: Session, username: str) -> User:
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign(session: Session, user: User, role: Role, centre_id: str | None) -> None:
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre_id))
    session.commit()


def test_allocator_uses_centre_entity_sequence_and_uuid7(session):
    centre = _make_centre(session, "MEL")
    sangat = _make_sangat(session, centre.id)
    family = Family(centre_id=centre.id)
    session.add(family)
    session.commit()

    lease = acquire_writer_lease(
        session,
        centre_id=centre.id,
        entity_type="sangat",
        writer_id="writer-a",
    )
    sangat_alias = allocate_human_reference(
        session,
        entity_type="sangat",
        entity_uuid=sangat.id,
        centre_id=centre.id,
        lease=lease,
    )
    family_lease = acquire_writer_lease(
        session,
        centre_id=centre.id,
        entity_type="family",
        writer_id="writer-a",
    )
    family_alias = allocate_human_reference(
        session,
        entity_type="family",
        entity_uuid=family.id,
        centre_id=centre.id,
        lease=family_lease,
    )

    assert sangat_alias.external_id == "SGT-MEL-000001"
    assert family_alias.external_id == "FAM-MEL-000001"
    assert UUID(sangat_alias.id).version == 7
    assert UUID(family_alias.id).version == 7


def test_database_scoped_request_allocation_and_reference_parser(
    session, configure_database_centre
) -> None:
    database_centre = _make_centre(session, "MEL")
    entity_centre = _make_centre(session, "SYD")
    sangat = _make_sangat(session, entity_centre.id)
    configure_database_centre(session, database_centre.id)
    assert session.exec(select(DatabaseCentre)).first() is not None
    alias = allocate_human_reference_for_request(
        session,
        entity_type="sangat",
        entity_uuid=sangat.id,
        centre_id=entity_centre.id,
        writer_id="request-writer",
    )

    assert alias.site_scope == database_centre.id
    assert parse_human_reference(
        alias.external_id,
        expected_entity_prefix="SGT",
        expected_centre_code="MEL",
    ) == ("SGT", "MEL", 1)
    assert (
        resolve_identifier(
            session,
            external_id=alias.external_id,
            entity_type="sangat",
            centre_id=entity_centre.id,
        )
        == alias
    )


@pytest.mark.parametrize(
    ("value", "expected_prefix", "expected_code"),
    [
        ("SGT-MEL-000001", "SVD", "MEL"),
        ("SGT-MEL-000001", "SGT", "SYD"),
        ("SVD-MEL-1", "SVD", "MEL"),
    ],
)
def test_parse_human_reference_rejects_invalid_namespace(
    value: str, expected_prefix: str, expected_code: str
) -> None:
    with pytest.raises(IdentifierError):
        parse_human_reference(
            value,
            expected_entity_prefix=expected_prefix,
            expected_centre_code=expected_code,
        )


def test_request_allocation_fails_closed_when_database_centre_row_is_unset(session) -> None:
    centre = _make_centre(session, "MEL")
    sangat = _make_sangat(session, centre.id)

    with pytest.raises(DatabaseCentreNotConfigured) as error:
        allocate_human_reference_for_request(
            session,
            entity_type="sangat",
            entity_uuid=sangat.id,
            centre_id=centre.id,
            writer_id="request-writer",
        )

    assert error.value.table_absent is False


def test_existing_request_alias_does_not_require_database_centre(session) -> None:
    centre = _make_centre(session, "MEL")
    sangat = _make_sangat(session, centre.id)
    alias = create_external_alias(
        session,
        source_system="sims",
        namespace="SGT-MEL",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sangat",
        external_id="SGT-MEL-000001",
        site_scope=centre.id,
        entity_uuid=sangat.id,
    )
    session.commit()

    assert (
        allocate_human_reference_for_request(
            session,
            entity_type="sangat",
            entity_uuid=sangat.id,
            centre_id=centre.id,
            writer_id="request-writer",
        )
        == alias
    )


def test_ensure_human_references_returns_existing_and_created_records(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "MEL")
    first = _make_sangat(session, centre.id, "First")
    second = _make_sangat(session, centre.id, "Second")
    family = Family(centre_id=centre.id)
    session.add_all(
        [
            family,
            Sevadar(
                sangat_id=first.id,
                simsv1_sevadar_id=20,
                status=SevadarStatus.CLOSED,
            ),
            Sevadar(
                sangat_id=second.id,
                simsv1_sevadar_id=10,
                status=SevadarStatus.PIPELINE,
            ),
        ]
    )
    session.commit()
    configure_database_centre(session, centre.id)

    first_run = ensure_human_references(session, writer_id="fixture")
    second_run = ensure_human_references(session, writer_id="fixture")

    sevadar_rows = [row for row in first_run if row.entity_type == "sevadar"]
    assert [row.entity_uuid for row in sevadar_rows] == [
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 10)).one().id,
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 20)).one().id,
    ]
    assert all(row.created for row in first_run)
    assert all(not row.created and row.classification == "existing" for row in second_run)


def _make_sevadar(session: Session, centre_id: str, name: str, v1_number: int | None) -> Sevadar:
    sevadar = Sevadar(
        sangat_id=_make_sangat(session, centre_id, name).id,
        simsv1_sevadar_id=v1_number,
        status=SevadarStatus.ACTIVE,
    )
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    return sevadar


def _sevadar_references(session: Session) -> dict[str, str]:
    aliases = session.exec(
        select(ExternalIdentifierAlias).where(ExternalIdentifierAlias.entity_type == "sevadar")
    ).all()
    return {alias.entity_uuid: alias.external_id for alias in aliases}


def _sevadar_next_sequence(session: Session) -> int:
    return session.exec(
        select(IdentifierNamespace.next_sequence).where(
            IdentifierNamespace.entity_type == "sevadar"
        )
    ).one()


def test_ensure_human_references_uses_v1_number_as_sevadar_sequence(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    v2_made = _make_sevadar(session, centre.id, "Later", None)
    low = _make_sevadar(session, centre.id, "Low", 1020)
    high = _make_sevadar(session, centre.id, "High", 8589)
    configure_database_centre(session, centre.id)

    first_run = ensure_human_references(session, writer_id="fixture")
    second_run = ensure_human_references(session, writer_id="fixture")

    expected = {
        low.id: "SVD-XXX-001020",
        high.id: "SVD-XXX-008589",
        v2_made.id: "SVD-XXX-008590",
    }
    assert _sevadar_references(session) == expected
    assert _sevadar_next_sequence(session) == 8591
    first_sevadars = {
        row.entity_uuid: (row.external_id, row.sequence, row.created)
        for row in first_run
        if row.entity_type == "sevadar"
    }
    assert first_sevadars == {
        low.id: ("SVD-XXX-001020", 1020, True),
        high.id: ("SVD-XXX-008589", 8589, True),
        v2_made.id: ("SVD-XXX-008590", 8590, True),
    }
    assert {
        row.entity_uuid: row.external_id for row in second_run if row.entity_type == "sevadar"
    } == expected
    assert all(not row.created for row in second_run)


def test_sevadar_made_after_v1_references_gets_next_sequence(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    _make_sevadar(session, centre.id, "Low", 1020)
    _make_sevadar(session, centre.id, "High", 8589)
    configure_database_centre(session, centre.id)
    ensure_human_references(session, writer_id="fixture")
    later = _make_sevadar(session, centre.id, "Later", None)

    alias = allocate_human_reference_for_request(
        session,
        entity_type="sevadar",
        entity_uuid=later.id,
        centre_id=centre.id,
        writer_id="request-writer",
    )

    assert alias.external_id == "SVD-XXX-008590"


def test_v1_sequence_floor_never_lowers_the_counter(session, configure_database_centre) -> None:
    centre = _make_centre(session, "XXX")
    v1_sevadar = _make_sevadar(session, centre.id, "Low", 1020)
    session.add(
        IdentifierNamespace(
            centre_id=centre.id,
            entity_type="sevadar",
            prefix="SVD-XXX",
            next_sequence=9500,
        )
    )
    session.commit()
    configure_database_centre(session, centre.id)

    ensure_human_references(session, writer_id="fixture")

    assert _sevadar_references(session) == {v1_sevadar.id: "SVD-XXX-001020"}
    assert _sevadar_next_sequence(session) == 9500


@pytest.mark.parametrize(
    ("stored", "shown"),
    [(0, "0"), (-5, "-5"), (1_000_000, "1000000"), ("A12", "'A12'"), (12.5, "12.5")],
)
def test_ensure_human_references_rejects_invalid_v1_number(
    session, configure_database_centre, stored: object, shown: str
) -> None:
    centre = _make_centre(session, "XXX")
    sevadar = _make_sevadar(session, centre.id, "Invalid", None)
    session.execute(
        text("UPDATE sevadar SET simsv1_sevadar_id = :value WHERE id = :sevadar_id"),
        {"value": stored, "sevadar_id": sevadar.id},
    )
    session.commit()
    configure_database_centre(session, centre.id)

    with pytest.raises(IdentifierError, match=f"v1 sevadar number {re.escape(shown)} "):
        ensure_human_references(session, writer_id="fixture")

    assert session.exec(select(ExternalIdentifierAlias)).all() == []


def test_ensure_human_references_refuses_v1_reference_held_by_another_sevadar(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    holder = _make_sevadar(session, centre.id, "Holder", None)
    _make_sevadar(session, centre.id, "Clash", 1020)
    configure_database_centre(session, centre.id)
    create_external_alias(
        session,
        source_system="sims",
        namespace="SVD-XXX",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sevadar",
        external_id="SVD-XXX-001020",
        site_scope=centre.id,
        entity_uuid=holder.id,
    )
    session.commit()

    with pytest.raises(IdentifierAliasConflict, match="v1 sevadar number 1020 "):
        ensure_human_references(session, writer_id="fixture")

    assert _sevadar_references(session) == {holder.id: "SVD-XXX-001020"}


def test_ensure_human_references_refuses_duplicate_v1_number(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    _make_sevadar(session, centre.id, "First", 1020)
    _make_sevadar(session, centre.id, "Second", 1020)
    configure_database_centre(session, centre.id)

    with pytest.raises(IdentifierAliasConflict, match="v1 sevadar number 1020 "):
        ensure_human_references(session, writer_id="fixture")


def _references(session: Session, entity_type: str) -> list[str]:
    return sorted(
        session.exec(
            select(ExternalIdentifierAlias.external_id).where(
                ExternalIdentifierAlias.entity_type == entity_type
            )
        ).all()
    )


def _next_sequences(session: Session) -> dict[str, int]:
    return dict(
        session.exec(
            select(IdentifierNamespace.entity_type, IdentifierNamespace.next_sequence)
        ).all()
    )


def _people_and_family(session: Session, centre_id: str) -> None:
    _make_sangat(session, centre_id, "First")
    _make_sangat(session, centre_id, "Second")
    _make_sevadar(session, centre_id, "Low", 1020)
    session.add(Family(centre_id=centre_id))
    session.commit()


def test_sangat_and_family_references_start_at_one_by_default(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    _people_and_family(session, centre.id)
    configure_database_centre(session, centre.id)

    ensure_human_references(session, writer_id="fixture")

    assert _references(session, "sangat") == ["SGT-XXX-000001", "SGT-XXX-000002", "SGT-XXX-000003"]
    assert _references(session, "family") == ["FAM-XXX-000001"]
    assert _references(session, "sevadar") == ["SVD-XXX-001020"]


def test_first_sangat_and_family_sequence_raises_those_counters(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    _people_and_family(session, centre.id)
    configure_database_centre(session, centre.id)

    ensure_human_references(session, writer_id="fixture", first_sangat_family_sequence=1000)

    assert _references(session, "sangat") == ["SGT-XXX-001000", "SGT-XXX-001001", "SGT-XXX-001002"]
    assert _references(session, "family") == ["FAM-XXX-001000"]
    assert _references(session, "sevadar") == ["SVD-XXX-001020"]
    assert _next_sequences(session) == {"sangat": 1003, "family": 1001, "sevadar": 1021}


def test_first_sangat_and_family_sequence_never_lowers_a_counter(
    session, configure_database_centre
) -> None:
    centre = _make_centre(session, "XXX")
    _make_sangat(session, centre.id, "Only")
    session.add(
        IdentifierNamespace(
            centre_id=centre.id, entity_type="sangat", prefix="SGT-XXX", next_sequence=1500
        )
    )
    session.commit()
    configure_database_centre(session, centre.id)

    ensure_human_references(session, writer_id="fixture", first_sangat_family_sequence=1000)

    assert _references(session, "sangat") == ["SGT-XXX-001500"]
    assert _next_sequences(session)["sangat"] == 1501


@pytest.mark.parametrize("value", [0, -1, 1_000_000, True, 12.5, "1000"])
def test_first_sangat_and_family_sequence_must_be_a_valid_sequence(
    session, configure_database_centre, value: Any
) -> None:
    centre = _make_centre(session, "XXX")
    _make_sangat(session, centre.id, "Only")
    configure_database_centre(session, centre.id)

    with pytest.raises(IdentifierError, match="first sangat and family reference number"):
        ensure_human_references(session, writer_id="fixture", first_sangat_family_sequence=value)

    assert session.exec(select(ExternalIdentifierAlias)).all() == []


def test_explicit_sequence_must_sit_below_the_counter(session) -> None:
    centre = _make_centre(session, "XXX")
    sevadar = _make_sevadar(session, centre.id, "Early", 1020)
    lease = acquire_writer_lease(
        session,
        centre_id=centre.id,
        entity_type="sevadar",
        writer_id="writer-a",
    )

    with pytest.raises(IdentifierError, match="below the counter"):
        allocate_human_reference(
            session,
            entity_type="sevadar",
            entity_uuid=sevadar.id,
            centre_id=centre.id,
            lease=lease,
            sequence=1020,
        )

    assert _sevadar_references(session) == {}


def test_active_writer_lease_fences_other_and_expired_writer(session):
    centre = _make_centre(session, "SYD")
    start = datetime.now(UTC)
    first = acquire_writer_lease(
        session,
        centre_id=centre.id,
        entity_type="sangat",
        writer_id="writer-a",
        now=start,
    )

    with pytest.raises(IdentifierLeaseConflict):
        acquire_writer_lease(
            session,
            centre_id=centre.id,
            entity_type="sangat",
            writer_id="writer-b",
            now=start + timedelta(seconds=1),
        )

    second = acquire_writer_lease(
        session,
        centre_id=centre.id,
        entity_type="sangat",
        writer_id="writer-b",
        now=start + timedelta(seconds=31),
    )
    assert second.epoch == first.epoch + 1
    assert second.lease_id != first.lease_id

    release_writer_lease(session, second)
    with pytest.raises(IdentifierLeaseConflict):
        release_writer_lease(session, first)


def test_external_alias_preserves_leading_zero_and_is_centre_scoped(session):
    centre_x = _make_centre(session, "MEL")
    centre_y = _make_centre(session, "SYD")
    sangat_x = _make_sangat(session, centre_x.id)
    sangat_y = _make_sangat(session, centre_y.id)
    create_external_alias(
        session,
        source_system="legacy_django",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="000042",
        site_scope=centre_x.id,
        entity_uuid=sangat_x.id,
        provenance={"source_column": "person_id"},
    )
    create_external_alias(
        session,
        source_system="legacy_django",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="000042",
        site_scope=centre_y.id,
        entity_uuid=sangat_y.id,
    )

    resolved = resolve_identifier(
        session,
        external_id="000042",
        entity_type="sangat",
        centre_id=centre_x.id,
    )

    assert resolved is not None
    assert resolved.external_id == "000042"
    assert resolved.entity_uuid == sangat_x.id


def test_overlapping_aliases_are_rejected(session):
    centre = _make_centre(session, "BNE")
    first_sangat = _make_sangat(session, centre.id, "First")
    second_sangat = _make_sangat(session, centre.id, "Second")
    start = datetime.now(UTC)
    create_external_alias(
        session,
        source_system="legacy",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="7",
        site_scope=centre.id,
        entity_uuid=first_sangat.id,
        valid_from=start,
        valid_to=start + timedelta(days=1),
    )

    with pytest.raises(IdentifierAliasConflict):
        create_external_alias(
            session,
            source_system="legacy",
            namespace="sangat",
            identifier_type=IdentifierType.LEGACY,
            entity_type="sangat",
            external_id="7",
            site_scope=centre.id,
            entity_uuid=second_sangat.id,
            valid_from=start + timedelta(hours=12),
        )


def test_identifier_resolver_route_enforces_centre_scope(authz_client, session):
    centre_x = _make_centre(session, "PER")
    centre_y = _make_centre(session, "ADL")
    sangat = _make_sangat(session, centre_x.id)
    create_external_alias(
        session,
        source_system="legacy",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="0012",
        site_scope=centre_x.id,
        entity_uuid=sangat.id,
    )
    user = _make_user(session, "identifier-reader")
    _assign(session, user, Role.CENTRE_ADMIN, centre_x.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/identifiers/resolve",
        json={
            "external_id": "0012",
            "entity_type": "sangat",
            "centre_id": centre_x.id,
        },
    )
    denied = authz_client.post(
        f"{API}/identifiers/resolve",
        json={
            "external_id": "0012",
            "entity_type": "sangat",
            "centre_id": centre_y.id,
        },
    )

    assert response.status_code == 200
    assert response.json()["entity_uuid"] == sangat.id
    assert denied.status_code == 403


def test_alias_table_stores_one_active_alias_per_key(session):
    centre = _make_centre(session, "HOB")
    sangat = _make_sangat(session, centre.id)
    alias = create_external_alias(
        session,
        source_system="legacy",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="9",
        site_scope=centre.id,
        entity_uuid=sangat.id,
    )
    session.commit()

    stored = session.get(ExternalIdentifierAlias, alias.id)
    assert stored is not None
    assert stored.active_key is not None


def test_sangat_creation_allocates_human_reference(
    authz_client, session, configure_database_centre
) -> None:
    centre = _make_centre(session, "CNS")
    configure_database_centre(session, centre.id)
    user = _make_user(session, "sangat-creator")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Created",
            "last_name": "Kaur",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    sangat_id = body["id"]
    assert body["human_ref"] == "SGT-CNS-000001"
    assert body["family_label"] == "FAM-CNS-000001"
    listed = authz_client.get(f"{API}/sangat", params={"centre_id": centre.id})
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["human_ref"] == body["human_ref"]
    alias = session.exec(
        select(ExternalIdentifierAlias).where(
            ExternalIdentifierAlias.entity_type == "sangat",
            ExternalIdentifierAlias.entity_uuid == sangat_id,
            ExternalIdentifierAlias.identifier_type == IdentifierType.HUMAN_REF,
        )
    ).one()
    assert alias.external_id == "SGT-CNS-000001"


def test_identifier_search_orders_aliases_and_name_matches(authz_client, session):
    centre = _make_centre(session, "MEL")
    exact_sangat = _make_sangat(session, centre.id, "Exact")
    name_sangat = _make_sangat(session, centre.id, "Alice")
    create_external_alias(
        session,
        source_system="sims",
        namespace="SGT-MEL",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sangat",
        external_id="SGT-MEL-000001",
        site_scope=centre.id,
        entity_uuid=exact_sangat.id,
    )
    create_external_alias(
        session,
        source_system="sims",
        namespace="SGT-MEL",
        identifier_type=IdentifierType.HUMAN_REF,
        entity_type="sangat",
        external_id="SGT-MEL-000002",
        site_scope=centre.id,
        entity_uuid=name_sangat.id,
    )
    user = _make_user(session, "identifier-search")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    exact = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "SGT-MEL-000001", "centre_id": centre.id},
    )
    prefix = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "SGT-MEL", "centre_id": centre.id},
    )
    name = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "Alice", "centre_id": centre.id},
    )

    assert exact.status_code == 200, exact.text
    assert exact.headers["cache-control"] == "no-store"
    assert exact.json()["items"][0]["match_kind"] == "exact"
    assert exact.json()["items"][0]["entity_uuid"] == exact_sangat.id
    assert prefix.json()["items"][0]["match_kind"] == "prefix"
    assert name.json()["items"][0]["match_kind"] == "name"
    assert name.json()["items"][0]["entity_uuid"] == name_sangat.id
    assert name.json()["items"][0]["human_ref"] == "SGT-MEL-000002"


def test_identifier_search_does_not_repeat_matching_preferred_name(authz_client, session):
    centre = _make_centre(session, "MEL")
    sangat = _make_sangat(session, centre.id, "Asha")
    sangat.last_name = "Iyer"
    sangat.preferred_name = "Asha"
    session.add(sangat)
    session.commit()
    user = _make_user(session, "identifier-display-name")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "Asha", "centre_id": centre.id, "entity_type": "sangat"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["display_name"] == "Asha Iyer"


def test_identifier_search_rejects_query_terms(authz_client, session):
    centre = _make_centre(session, "SYD")
    user = _make_user(session, "identifier-query")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/identifiers/search?term=secret",
        json={"term": "safe", "centre_id": centre.id},
    )

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["detail"][0]["type"] == "extra_forbidden"


def test_identifier_search_reports_ambiguous_aliases(authz_client, session):
    centre = _make_centre(session, "BNE")
    first_sangat = _make_sangat(session, centre.id, "First")
    second_sangat = _make_sangat(session, centre.id, "Second")
    for source_system, sangat in (("legacy_a", first_sangat), ("legacy_b", second_sangat)):
        create_external_alias(
            session,
            source_system=source_system,
            namespace="sangat",
            identifier_type=IdentifierType.LEGACY,
            entity_type="sangat",
            external_id="DUPLICATE-7",
            site_scope=centre.id,
            entity_uuid=sangat.id,
        )
    user = _make_user(session, "identifier-collision")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "DUPLICATE-7", "centre_id": centre.id},
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == [
        {
            "entity_type": "ambiguous",
            "entity_uuid": None,
            "centre_id": centre.id,
            "display_name": None,
            "human_ref": None,
            "matched_identifier": "DUPLICATE-7",
            "identifier_type": None,
            "source_system": None,
            "namespace": None,
            "match_kind": "collision",
            "collision": True,
        }
    ]


def test_identifier_search_matches_literal_wildcards(authz_client, session):
    centre = _make_centre(session, "ADL")
    sangat = _make_sangat(session, centre.id, "Wildcard")
    create_external_alias(
        session,
        source_system="legacy",
        namespace="sangat",
        identifier_type=IdentifierType.LEGACY,
        entity_type="sangat",
        external_id="AB*CD",
        site_scope=centre.id,
        entity_uuid=sangat.id,
    )
    user = _make_user(session, "identifier-wildcard")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)

    exact = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "AB*CD", "centre_id": centre.id},
    )
    prefix = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "AB*", "centre_id": centre.id},
    )

    assert exact.status_code == 200, exact.text
    assert exact.json()["items"][0]["matched_identifier"] == "AB*CD"
    assert prefix.status_code == 200, prefix.text
    assert prefix.json()["items"][0]["matched_identifier"] == "AB*CD"


def test_identifier_search_enforces_centre_scope(authz_client, session):
    centre_x = _make_centre(session, "CNS")
    centre_y = _make_centre(session, "PER")
    user = _make_user(session, "identifier-centre-scope")
    _assign(session, user, Role.CENTRE_ADMIN, centre_x.id)
    authz_client.set_user(user)

    response = authz_client.post(
        f"{API}/identifiers/search",
        json={"term": "AB", "centre_id": centre_y.id},
    )

    assert response.status_code == 403
    assert response.json()["detail"]
    assert response.headers["cache-control"] == "no-store"


def test_identifier_search_rate_limit_is_no_store(authz_client, session, monkeypatch):
    centre = _make_centre(session, "HOB")
    user = _make_user(session, "identifier-rate-limit")
    _assign(session, user, Role.CENTRE_ADMIN, centre.id)
    authz_client.set_user(user)
    monkeypatch.setattr("app.services.identifiers.SEARCH_MAX_REQUESTS", 1)
    body = {"term": "AB", "centre_id": centre.id}

    first = authz_client.post(f"{API}/identifiers/search", json=body)
    limited = authz_client.post(f"{API}/identifiers/search", json=body)

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["cache-control"] == "no-store"


def test_unconfigured_database_centre_reports_a_service_error(authz_client, session: Session):
    """An unconfigured database centre is an operator problem, not a client one.

    Migration 0130 creates database_centre empty and nothing backfills it, so a
    deployment upgraded through it reaches this state. The request is valid;
    the server cannot serve it until someone configures the owning centre.
    """
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.flush()
    user = User(username="unconfigured-admin", email="unconfigured-admin@example.com")
    session.add(user)
    session.flush()
    role = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    authz_client.set_user(user)
    # set_user configures the owning centre for convenience, which is why no
    # route test has ever covered the unconfigured state. Clear it.
    for row in session.exec(select(DatabaseCentre)).all():
        session.delete(row)
    session.commit()

    response = authz_client.post(
        "/api/v1/sangat",
        json={
            "centre_id": centre.id,
            "first_name": "Unconfigured",
            "last_name": "Person",
            "gender": "FEMALE",
            "family": {"suburb": "Carlton"},
        },
    )

    assert response.status_code == 503, response.text
    assert "database centre" in response.json()["detail"].lower()
