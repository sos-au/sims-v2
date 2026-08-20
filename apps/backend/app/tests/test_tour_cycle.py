"""Plan 13 Package 1 Tour cycle lifecycle coverage."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from sqlmodel import Session, select

from app.api.routes.tour import create_cycle, list_cycles, transition_cycle
from app.models.centre import Centre
from app.models.tour import (
    TourCycleAction,
    TourCycleCreate,
    TourCycleStatus,
    TourCycleTransitionRequest,
)
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import EffectiveAccess

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _access(centre_id: str, permissions: frozenset[str] | None = None) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: permissions or frozenset({"tour.read", "tour.manage"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def _body(centre_id: str) -> TourCycleCreate:
    return TourCycleCreate(
        centre_id=centre_id,
        name="Master Tour 2027",
        cycle_year=2027,
        eoi_open_at=datetime(2027, 1, 1, tzinfo=UTC),
        eoi_close_at=datetime(2027, 2, 1, tzinfo=UTC),
        attendance_cutoff_at=datetime(2027, 2, 15, tzinfo=UTC),
    )


def _operator(session: Session) -> User:
    operator = session.get(User, "operator-1")
    if operator is None:
        operator = User(id="operator-1", username="operator-1")
        session.add(operator)
        role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
        session.add(UserCentreRole(user_id=operator.id, role_id=role.id, centre_id=None))
        session.commit()
    return operator


def test_tour_cycle_transitions_are_guarded_and_audited(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.commit()
    access = _access(centre.id)
    operator = _operator(migrated_session)

    cycle = create_cycle(
        db=migrated_session,
        current_user=operator,
        access=access,
        body=_body(centre.id),
    )
    assert cycle.status == TourCycleStatus.DRAFT
    assert cycle.eoi_open_at.tzinfo == UTC

    opened = transition_cycle(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=TourCycleTransitionRequest(action=TourCycleAction.OPEN, reason="EOI opened"),
    )
    assert opened.status == TourCycleStatus.OPEN

    with pytest.raises(HTTPException, match="Cannot apply OPEN"):
        transition_cycle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=TourCycleTransitionRequest(action=TourCycleAction.OPEN),
        )

    audit = migrated_session.execute(
        text(
            "SELECT action, field, old_value, new_value, reason FROM audit_log "
            "WHERE entity_type = 'tour_cycle' AND entity_id = :id ORDER BY created_at"
        ),
        {"id": cycle.id},
    ).all()
    assert [(row.action, row.field, row.old_value, row.new_value, row.reason) for row in audit] == [
        ("tour.cycle_transition", "status", "DRAFT", "OPEN", "EOI opened"),
    ]


def test_tour_cycle_window_and_scope_validation(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    other_centre = Centre(name="Sydney", code="SYD", state="NSW")
    migrated_session.add_all([centre, other_centre])
    migrated_session.commit()

    operator = _operator(migrated_session)
    create_cycle(
        db=migrated_session,
        current_user=operator,
        access=_access(centre.id),
        body=_body(centre.id),
    )
    create_cycle(
        db=migrated_session,
        current_user=operator,
        access=_access(other_centre.id),
        body=_body(other_centre.id),
    )

    with pytest.raises(ValidationError, match="eoi_close_at"):
        TourCycleCreate(
            centre_id=centre.id,
            name="Invalid Tour",
            cycle_year=2027,
            eoi_open_at=datetime(2027, 2, 1, tzinfo=UTC),
            eoi_close_at=datetime(2027, 1, 1, tzinfo=UTC),
            attendance_cutoff_at=datetime(2027, 3, 1, tzinfo=UTC),
        )

    mixed_access = EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={
            centre.id: frozenset({"tour.read", "tour.manage"}),
            other_centre.id: frozenset({"rotation.read"}),
        },
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )
    visible = list_cycles(
        db=migrated_session,
        current_user=operator,
        access=mixed_access,
        centre_id=None,
    )
    assert [item.centre_id for item in visible] == [centre.id]

    with pytest.raises(HTTPException, match="tour.manage"):
        create_cycle(
            db=migrated_session,
            current_user=operator,
            access=mixed_access,
            body=_body(other_centre.id),
        )
