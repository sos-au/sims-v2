"""Hosted guest handoff and temporary attendance subjects."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from app.models.attendance_intake import (
    TemporaryCardIssueRequest,
    TemporarySubjectAttendance,
    TemporarySubjectCreate,
)
from app.models.centre import Centre
from app.models.hosted_guest import HostedGuestImportRequest, HostedGuestProfile
from app.models.operational_placement import PlacementCreate
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.seva import SevaRole, SevaStatus
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarProfileKind, SevdarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services import guest_handoff as guest_service
from app.services import operational_placement as placement_service
from app.services import temporary_subject as temp_service
from app.services.qr_credentials import issue_qr_credential, resolve_qr_credential
from app.services.seva_service import SevaCreateBody, create_seva_for_sevadar
from app.services.sevadar_centre import sevadar_home_centre_id, sevadar_may_operate_at

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@dataclass(frozen=True)
class _World:
    centre_a: Centre
    centre_b: Centre
    event_b: Event
    area_b: SevaArea
    sevadar_a: Sevadar


def _world(session: Session) -> _World:
    centre_a = Centre(name="Home Centre", code="HST-A", state="VIC")
    centre_b = Centre(name="Ops Centre", code="HST-B", state="NSW")
    type_b = EventType(code="HST-B", name="Ops Type")
    session.add_all([centre_a, centre_b, type_b])
    session.commit()

    cat_b = SevaArea(event_type_id=type_b.id, name="Cat B", code="HST.CAT.B", depth=0)
    session.add(cat_b)
    session.commit()
    mid_b = SevaArea(
        event_type_id=type_b.id, name="Mid B", code="HST.MID.B", depth=1, parent_id=cat_b.id
    )
    session.add(mid_b)
    session.commit()
    area_b = SevaArea(
        event_type_id=type_b.id, name="Area B", code="HST.AREA.B", depth=2, parent_id=mid_b.id
    )
    event_b = Event(centre_id=centre_b.id, event_type_id=type_b.id, name="Event B", is_active=True)
    sangat_a = Sangat(
        centre_id=centre_a.id, first_name="Visiting", last_name="Sevadar", mobile="0400000001"
    )
    session.add_all([area_b, event_b, sangat_a])
    session.commit()

    sevadar_a = Sevadar(sangat_id=sangat_a.id, status=SevdarStatus.ACTIVE)
    session.add(sevadar_a)
    session.commit()
    return _World(
        centre_a=centre_a,
        centre_b=centre_b,
        event_b=event_b,
        area_b=area_b,
        sevadar_a=sevadar_a,
    )


def _actor(session: Session, *centre_ids: str) -> str:
    from app.models.base import new_uuid

    user = User(username=f"hst-{new_uuid()[:8]}", email="hst@example.invalid")
    session.add(user)
    session.commit()
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    for centre_id in centre_ids:
        admin = session.exec(
            select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
        ).one()
        session.add(UserCentreRole(user_id=user.id, role_id=admin.id, centre_id=centre_id))
    session.commit()
    return user.id


def test_guest_handoff_import_enables_local_seva_and_qr(migrated_session: Session) -> None:
    """Home centre exports handoff; ops centre imports a local hosted guest profile."""
    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)

    placement = placement_service.create_placement(
        migrated_session,
        sevadar_id=world.sevadar_a.id,
        body=PlacementCreate(centre_id=world.centre_b.id, reason="Tour support"),
        actor_id=actor,
    )
    export = guest_service.export_placement_handoff(
        migrated_session, sevadar_id=world.sevadar_a.id, placement_id=placement.id
    )
    packet = export.packet
    assert export.filename.endswith(".json")
    assert export.filename.startswith("SVD-")
    assert "guest-handoff-" in export.filename
    assert packet.ops_centre_code.lower() in export.filename

    imported = guest_service.import_hosted_guest(
        migrated_session,
        body=HostedGuestImportRequest(packet=packet, ops_centre_id=world.centre_b.id),
        actor_id=actor,
    )
    assert imported.status.value == "ACTIVE"
    local = migrated_session.get(Sevadar, imported.local_sevadar_id)
    assert local is not None
    assert local.profile_kind == SevadarProfileKind.HOSTED_GUEST.value
    assert local.id != world.sevadar_a.id
    assert sevadar_home_centre_id(migrated_session, local.id) == world.centre_b.id
    assert sevadar_may_operate_at(
        migrated_session, sevadar_id=local.id, centre_id=world.centre_b.id
    )

    issued = issue_qr_credential(
        migrated_session, sevadar_id=local.id, centre_id=world.centre_b.id, actor_id=actor
    )
    resolved = resolve_qr_credential(
        migrated_session, token=issued.token, centre_id=world.centre_b.id
    )
    assert resolved.sevadar_id == local.id

    seva = create_seva_for_sevadar(
        migrated_session,
        sevadar_id=local.id,
        body=SevaCreateBody(
            event_id=world.event_b.id,
            seva_area_id=world.area_b.id,
            role=SevaRole.SEVADAR,
            status=SevaStatus.ACTIVE,
        ),
        current_user_id=actor,
    )
    assert seva.id is not None

    profile = migrated_session.exec(
        select(HostedGuestProfile).where(HostedGuestProfile.handoff_id == packet.handoff_id)
    ).first()
    assert profile is not None
    assert profile.home_sevadar_id == world.sevadar_a.id

    replay = guest_service.import_hosted_guest(
        migrated_session,
        body=HostedGuestImportRequest(packet=packet, ops_centre_id=world.centre_b.id),
        actor_id=actor,
    )
    assert replay.id == imported.id

    listed = guest_service.list_hosted_guests(
        migrated_session, centre_id=world.centre_b.id
    )
    assert any(row.id == imported.id for row in listed.items)

    with pytest.raises(HTTPException) as blocked:
        placement_service.create_placement(
            migrated_session,
            sevadar_id=local.id,
            body=PlacementCreate(centre_id=world.centre_a.id, reason="should fail"),
            actor_id=actor,
        )
    assert blocked.value.status_code == 422
    assert "home-centre" in str(blocked.value.detail).lower()


def test_end_hosted_guest_allows_reimport(migrated_session: Session) -> None:
    """Ending a visit must release the home alias so a new handoff can import."""
    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)
    placement = placement_service.create_placement(
        migrated_session,
        sevadar_id=world.sevadar_a.id,
        body=PlacementCreate(centre_id=world.centre_b.id, reason="visit 1"),
        actor_id=actor,
    )
    first = guest_service.export_placement_handoff(
        migrated_session, sevadar_id=world.sevadar_a.id, placement_id=placement.id
    )
    imported = guest_service.import_hosted_guest(
        migrated_session,
        body=HostedGuestImportRequest(packet=first.packet, ops_centre_id=world.centre_b.id),
        actor_id=actor,
    )
    guest_service.end_hosted_guest(migrated_session, profile_id=imported.id, actor_id=actor)

    second = guest_service.export_placement_handoff(
        migrated_session, sevadar_id=world.sevadar_a.id, placement_id=placement.id
    )
    assert second.packet.handoff_id != first.packet.handoff_id
    reimported = guest_service.import_hosted_guest(
        migrated_session,
        body=HostedGuestImportRequest(packet=second.packet, ops_centre_id=world.centre_b.id),
        actor_id=actor,
    )
    assert reimported.status.value == "ACTIVE"
    assert reimported.local_sevadar_id != imported.local_sevadar_id
    assert reimported.handoff_id == second.packet.handoff_id


def test_handoff_hash_survives_iso_z_round_trip(migrated_session: Session) -> None:
    """Downloaded JSON uses …Z timestamps; re-import hash must still verify."""
    import json

    from app.models.hosted_guest import GuestHandoffPacket
    from app.services.guest_handoff import compute_payload_hash, verify_packet_hash

    world = _world(migrated_session)
    actor = _actor(migrated_session, world.centre_a.id, world.centre_b.id)
    placement = placement_service.create_placement(
        migrated_session,
        sevadar_id=world.sevadar_a.id,
        body=PlacementCreate(centre_id=world.centre_b.id, reason="hash round trip"),
        actor_id=actor,
    )
    export = guest_service.export_placement_handoff(
        migrated_session, sevadar_id=world.sevadar_a.id, placement_id=placement.id
    )
    wire = json.loads(json.dumps({"packet": export.packet.model_dump()}, default=str))
    # Simulate API/client ISO-Z encoding.
    wire["packet"]["valid_from"] = (
        export.packet.valid_from.replace(tzinfo=None).isoformat() + "Z"
        if export.packet.valid_from.tzinfo is None
        else export.packet.valid_from.isoformat().replace("+00:00", "Z")
    )
    restored = GuestHandoffPacket.model_validate(wire["packet"])
    assert compute_payload_hash(restored) == restored.payload_hash
    verify_packet_hash(restored)


def test_temporary_subject_issue_card_and_check_in(migrated_session: Session) -> None:
    centre = Centre(name="Gate Centre", code="GATE-1", state="VIC")
    migrated_session.add(centre)
    migrated_session.commit()
    actor = _actor(migrated_session, centre.id)

    subject = temp_service.create_temporary_subject(
        migrated_session,
        body=TemporarySubjectCreate(centre_id=centre.id, first_name="Unknown"),
        actor_id=actor,
    )
    issued = temp_service.issue_temporary_card(
        migrated_session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(centre_id=centre.id, check_in=True),
        actor_id=actor,
    )
    assert issued.attendance_id is not None
    assert issued.display_code.startswith("T")

    resolved = temp_service.resolve_temporary_bearer(
        migrated_session, bearer_token=issued.bearer_token, centre_id=centre.id
    )
    assert resolved.id == subject.id

    attendance_id = temp_service.check_in_temporary_subject(
        migrated_session, subject_id=subject.id, centre_id=centre.id, actor_id=actor
    )
    assert attendance_id == issued.attendance_id

    rows = migrated_session.exec(
        select(TemporarySubjectAttendance).where(
            TemporarySubjectAttendance.temporary_subject_id == subject.id
        )
    ).all()
    assert len(rows) == 1
