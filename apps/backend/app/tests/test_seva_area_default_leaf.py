"""Decision 030 — default assignable leaf under seva area."""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from app.models.role_enum import Role
from app.models.seva import Seva, SevaRole, SevaStatus
from app.models.seva_area import EventType, SevaArea
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.seva_area_taxonomy import (
    backfill_default_leaves,
    ensure_default_leaf_for_area,
    generate_seva_area_code,
)

pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


def _make_user(session: Session, email: str) -> User:
    user = User(username=email.split("@", 1)[0], email=email)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _assign_national_admin(session: Session, user: User) -> None:
    role_row = session.exec(
        select(RoleModel).where(RoleModel.name == Role.NATIONAL_ADMIN.value)
    ).first()
    session.add(UserCentreRole(user_id=user.id, role_id=role_row.id, centre_id=None))
    session.commit()


def test_create_area_auto_creates_same_named_leaf(authz_client, session: Session) -> None:
    et = EventType(code="ET-D029", name="Type D029")
    from app.models.centre import Centre

    centre = Centre(name="D029 Centre", code="D029")
    cat = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Category D029",
        code="CAT.D029",
        depth=0,
    )
    session.add_all([centre, et, cat])
    session.commit()
    session.refresh(cat)

    user = _make_user(session, "nat-d029@sims.org.au")
    _assign_national_admin(session, user)
    authz_client.set_user(user)

    resp = authz_client.post(
        "/api/v1/seva-areas",
        json={"parent_id": cat.id, "parent_centre_id": centre.id, "name": "Kitchen"},
    )
    assert resp.status_code == 201, resp.text
    area_id = resp.json()["id"]
    assert resp.json()["depth"] == 1

    leaf = session.exec(
        select(SevaArea).where(
            SevaArea.parent_id == area_id,
            SevaArea.is_active == True,  # noqa: E712
        )
    ).first()
    assert leaf is not None
    assert leaf.depth == 2
    assert leaf.name == "Kitchen"


def test_generate_seva_area_code_uses_canonical_name_reference(session: Session) -> None:
    from app.models.centre import Centre

    centre = Centre(name="Canonical Centre", code="CANONICAL")
    event_type = EventType(code="regular_seva", name="Regular Seva")
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Administration",
        code="regular_seva.administration",
        depth=0,
    )
    session.add_all([centre, event_type, category])
    session.commit()

    assert (
        generate_seva_area_code(
            session,
            "Audio Visual",
            category.code,
            centre.id,
        )
        == "regular_seva.administration.audio_visual"
    )


def test_backfill_remaps_seva_from_terminal_area(session: Session) -> None:
    et = EventType(code="ET-BF", name="Type BF")
    from app.models.centre import Centre

    centre = Centre(name="BF Centre", code="BFC")
    cat = SevaArea(
        parent_centre_id=centre.id, event_type_id=et.id, name="Cat BF", code="CAT.BF", depth=0
    )
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        parent_id=cat.id,
        name="Parking",
        code="AREA.BF.PARK",
        depth=1,
    )
    session.add_all([centre, et, cat, area])
    session.commit()
    session.refresh(area)

    # Minimal seva row pointing at terminal depth-1 (pre-Decision 030 shape).
    from app.models.sangat import GenderEnum, Sangat
    from app.models.seva_area import Event
    from app.models.sevadar import Sevadar

    event = Event(centre_id=centre.id, event_type_id=et.id, name="BF Event", is_active=True)
    sangat = Sangat(
        centre_id=centre.id,
        first_name="BF",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(event)
    session.add(sangat)
    session.commit()
    session.refresh(sangat)
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    seva = Seva(
        sevadar_id=sevadar.id,
        event_id=event.id,
        seva_area_id=area.id,
        role=SevaRole.SEVADAR,
        status=SevaStatus.ACTIVE,
    )
    session.add(seva)
    session.commit()
    session.refresh(seva)

    result = backfill_default_leaves(session)
    assert result["leaves_created"] >= 1
    session.refresh(seva)
    leaf = session.get(SevaArea, seva.seva_area_id)
    assert leaf is not None
    assert leaf.depth == 2
    assert leaf.name == "Parking"
    assert leaf.parent_id == area.id


def test_ensure_idempotent(session: Session) -> None:
    et = EventType(code="ET-ID", name="Type ID")
    from app.models.centre import Centre

    centre = Centre(name="ID Centre", code="IDC")
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=et.id,
        name="Audio",
        code="AREA.ID.AUD",
        depth=1,
    )
    session.add_all([centre, et, area])
    session.commit()
    session.refresh(area)
    first = ensure_default_leaf_for_area(session, area)
    session.commit()
    second = ensure_default_leaf_for_area(session, area)
    assert first is not None and second is not None
    assert first.id == second.id
