"""Seva comments round-trip through the API and audit trail."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role
from app.models.sangat import Sangat
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Sevadar, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole

API = "/api/v1/sevadars"
SEVA_API = "/api/v1/seva"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _fixture(session: Session, suffix: str) -> tuple[Event, SevaArea, Sevadar, User]:
    centre = Centre(name=f"Centre {suffix}", code=f"CM{suffix}")
    session.add(centre)
    session.commit()
    session.refresh(centre)

    event_type = EventType(code=f"ET-{suffix}", name=f"Type {suffix}")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name=f"Category {suffix}",
        code=f"CAT.{suffix}",
        depth=0,
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=category.id,
        name=f"Area {suffix}",
        code=f"AREA.{suffix}",
        depth=1,
    )
    leaf = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        parent_id=area.id,
        name=f"Leaf {suffix}",
        code=f"LEAF.{suffix}",
        depth=2,
    )
    session.add_all([event_type, category, area, leaf])
    session.commit()
    session.refresh(leaf)

    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name=f"Event {suffix}",
        is_active=True,
    )
    sangat = Sangat(centre_id=centre.id, first_name=f"Person {suffix}", last_name="Test")
    session.add_all([event, sangat])
    session.commit()
    session.refresh(event)
    session.refresh(sangat)

    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)

    user = User(username=f"admin-{suffix.lower()}", email=f"admin{suffix.lower()}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.CENTRE_ADMIN.value)
    ).one()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=centre.id))
    session.commit()
    return event, leaf, sevadar, user


def _create(authz_client, sevadar_id: str, event: Event, leaf: SevaArea, **extra) -> dict:
    response = authz_client.post(
        f"{API}/{sevadar_id}/seva",
        json={
            "event_id": event.id,
            "seva_area_id": leaf.id,
            "role": "SEVADAR",
            "start_date": "2026-08-01",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_stores_and_returns_normalised_comments(authz_client, session: Session) -> None:
    event, leaf, sevadar, user = _fixture(session, "CRE")
    authz_client.set_user(user)

    body = _create(authz_client, sevadar.id, event, leaf, comments="  Knows the sound desk  ")

    assert body["comments"] == "Knows the sound desk"
    row = session.get(Seva, body["id"])
    assert row is not None and row.comments == "Knows the sound desk"


def test_edit_sets_comments_and_read_returns_them(authz_client, session: Session) -> None:
    event, leaf, sevadar, user = _fixture(session, "EDT")
    authz_client.set_user(user)
    created = _create(authz_client, sevadar.id, event, leaf)

    response = authz_client.patch(
        f"{SEVA_API}/{created['id']}", json={"comments": "Moved to evening shift"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["comments"] == "Moved to evening shift"

    read = authz_client.get(f"{SEVA_API}/{created['id']}")
    assert read.status_code == 200, read.text
    assert read.json()["comments"] == "Moved to evening shift"

    changes = session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == created["id"],
            AuditLog.action == "seva.update",
            AuditLog.field == "comments",
        )
    ).all()
    assert len(changes) == 1
    assert changes[0].old_value is None
    assert changes[0].new_value == "Moved to evening shift"


def test_closing_a_seva_records_a_comment(authz_client, session: Session) -> None:
    event, leaf, sevadar, user = _fixture(session, "CLO")
    authz_client.set_user(user)
    created = _create(authz_client, sevadar.id, event, leaf)

    response = authz_client.patch(
        f"{SEVA_API}/{created['id']}",
        json={
            "status": "CLOSED",
            "end_date": "2026-09-01",
            "comments": "Relocated interstate",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CLOSED"
    assert body["end_date"] == "2026-09-01"
    assert body["comments"] == "Relocated interstate"


def test_blank_comment_clears_rather_than_storing_empty(authz_client, session: Session) -> None:
    event, leaf, sevadar, user = _fixture(session, "CLR")
    authz_client.set_user(user)
    created = _create(authz_client, sevadar.id, event, leaf, comments="Temporary note")

    response = authz_client.patch(f"{SEVA_API}/{created['id']}", json={"comments": "   "})
    assert response.status_code == 200, response.text
    assert response.json()["comments"] is None

    session.expire_all()
    row = session.get(Seva, created["id"])
    assert row is not None and row.comments is None


def test_omitting_comments_leaves_the_existing_one_untouched(
    authz_client, session: Session
) -> None:
    event, leaf, sevadar, user = _fixture(session, "KEP")
    authz_client.set_user(user)
    created = _create(authz_client, sevadar.id, event, leaf, comments="Keep me")

    response = authz_client.patch(f"{SEVA_API}/{created['id']}", json={})
    assert response.status_code == 200, response.text
    assert response.json()["comments"] == "Keep me"


def test_comment_over_the_cap_is_rejected(authz_client, session: Session) -> None:
    event, leaf, sevadar, user = _fixture(session, "CAP")
    authz_client.set_user(user)
    created = _create(authz_client, sevadar.id, event, leaf)

    response = authz_client.patch(f"{SEVA_API}/{created['id']}", json={"comments": "x" * 501})
    assert response.status_code == 422, response.text
