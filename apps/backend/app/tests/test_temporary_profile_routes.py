"""Temporary profile routes check the temporary_profile codes (owner, 23 Dec 2026)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from sqlmodel import Session, select

from app.models.attendance_intake import TemporaryCardIssueRequest, TemporarySubjectCreate
from app.models.base import new_uuid
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.seva_area import Event, EventType
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole
from app.services import temporary_subject as temp_service

API = "/api/v1"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]

READ = "temporary_profile.read"
WRITE = "temporary_profile.write"
MANUAL = "temporary_profile.manual"
QR = "attendance.qr"
EVENT = "event-temp"
SESSION_KEY = "session-temp"


@dataclass
class World:
    centre: Centre
    other: Centre
    subject_id: str
    bearer: str
    assignment_id: str


def _centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _user(session: Session, name: str, codes: tuple[str, ...], centre: Centre) -> User:
    user = User(username=name, email=f"{name}@example.invalid")
    session.add(user)
    role = RoleModel(
        name=f"CUSTOM_{name.upper()}",
        label=name,
        label_key=name,
        is_system=False,
        is_national=False,
        owner_centre_id=centre.id,
    )
    session.add(role)
    session.flush()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(UserCentreRole(user_id=user.id, role_id=role.id, centre_id=centre.id))
    session.commit()
    return user


def _world(session: Session) -> World:
    centre = _centre(session, "TMPX")
    other = _centre(session, "TMPY")
    event_type = EventType(code=f"TMP-{new_uuid()[:8]}", name="Temporary attendance event")
    session.add(event_type)
    session.flush()
    session.add(Event(id=EVENT, centre_id=centre.id, event_type_id=event_type.id, name=EVENT))
    actor = User(username="temp-actor", email="temp-actor@example.invalid")
    session.add(actor)
    admin = session.exec(select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN)).one()
    session.add(UserCentreRole(user_id=actor.id, role_id=admin.id, centre_id=centre.id))
    session.commit()
    subject = temp_service.create_temporary_subject(
        session,
        body=TemporarySubjectCreate(
            centre_id=centre.id,
            first_name="Gate",
            last_name="Visitor",
            mobile="0400 000 000",
            email="visitor@example.invalid",
        ),
        actor_id=actor.id,
    )
    issued = temp_service.issue_temporary_card(
        session,
        subject_id=subject.id,
        body=TemporaryCardIssueRequest(
            centre_id=centre.id,
            event_id=EVENT,
            session_key=SESSION_KEY,
            idempotency_key="temporary-profile-route-1",
        ),
        actor_id=actor.id,
    )
    assert issued.assignment_id is not None
    return World(centre, other, subject.id, issued.bearer_token, issued.assignment_id)


def _list(client, world: World, centre_id: str | None = None):
    return client.get(
        f"{API}/temporary-subjects", params={"centre_id": centre_id or world.centre.id}
    )


def _create(client, world: World):
    return client.post(
        f"{API}/temporary-subjects", json={"centre_id": world.centre.id, "first_name": "New"}
    )


def _issue(client, world: World):
    return client.post(
        f"{API}/temporary-subjects/{world.subject_id}/issue-card",
        json={
            "centre_id": world.centre.id,
            "event_id": EVENT,
            "session_key": SESSION_KEY,
            "idempotency_key": "temporary-profile-route-2",
        },
    )


def _transition(client, world: World):
    return client.post(
        f"{API}/attendance-intake/temporary-cards/{world.assignment_id}/transition",
        json={
            "centre_id": world.centre.id,
            "transition": "RETURN",
            "idempotency_key": "temporary-profile-route-3",
        },
    )


def _resolve(client, world: World):
    return client.post(
        f"{API}/temporary-subjects/resolve-bearer",
        json={
            "bearer_token": world.bearer,
            "centre_id": world.centre.id,
            "event_id": EVENT,
            "session_key": SESSION_KEY,
        },
    )


def _bearer_check_in(client, world: World):
    return client.post(
        f"{API}/temporary-subjects/{world.subject_id}/check-in",
        json={
            "centre_id": world.centre.id,
            "bearer_token": world.bearer,
            "event_id": EVENT,
            "session_key": SESSION_KEY,
        },
    )


def _manual_check_in(client, world: World):
    return client.post(
        f"{API}/temporary-subjects/{world.subject_id}/check-in",
        json={"centre_id": world.centre.id},
    )


def _as(authz_client, session: Session, world: World, *codes: str) -> None:
    authz_client.set_user(_user(session, f"u{new_uuid()[-12:]}", codes, world.centre))


def _assert_identity(body: dict, *, visible: bool) -> None:
    expected = ("Gate", "Visitor", "0400 000 000", "visitor@example.invalid")
    actual = (body["first_name"], body["last_name"], body["mobile"], body["email"])
    assert actual == (expected if visible else (None, None, None, None))


def test_read_holder_sees_every_field_and_cannot_change(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, READ)

    listed = _list(authz_client, world)
    assert listed.status_code == 200
    _assert_identity(listed.json()["items"][0], visible=True)
    resolved = _resolve(authz_client, world)
    assert resolved.status_code == 200
    _assert_identity(resolved.json(), visible=True)
    for response in (
        _create(authz_client, world),
        _issue(authz_client, world),
        _transition(authz_client, world),
        _bearer_check_in(authz_client, world),
        _manual_check_in(authz_client, world),
    ):
        assert response.status_code == 403


def test_write_holder_reads_and_changes(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, WRITE)

    assert _list(authz_client, world).status_code == 200
    assert _resolve(authz_client, world).status_code == 200
    assert _create(authz_client, world).status_code == 201
    assert _issue(authz_client, world).status_code != 403
    assert _transition(authz_client, world).status_code != 403
    assert _manual_check_in(authz_client, world).status_code == 403


def test_qr_holder_checks_in_by_card_only(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, QR)

    assert _list(authz_client, world).status_code == 403
    resolved = _resolve(authz_client, world)
    assert resolved.status_code == 200
    _assert_identity(resolved.json(), visible=False)
    assert _manual_check_in(authz_client, world).status_code == 403
    assert _bearer_check_in(authz_client, world).status_code != 403


def test_manual_holder_checks_in_without_card_only(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, MANUAL)

    assert _list(authz_client, world).status_code == 403
    assert _bearer_check_in(authz_client, world).status_code == 403
    assert _manual_check_in(authz_client, world).status_code != 403


def test_attendance_reader_has_no_access(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, "attendance.read")

    assert _list(authz_client, world).status_code == 403
    assert _resolve(authz_client, world).status_code == 403


def test_read_holder_is_refused_at_another_centre(authz_client, session) -> None:
    world = _world(session)
    _as(authz_client, session, world, READ)

    assert _list(authz_client, world, world.other.id).status_code == 403
