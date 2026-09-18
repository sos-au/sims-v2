"""Database-centre human-reference backfill command coverage."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlmodel import Session, select

from app.cli import CliError, _run_identifier_backfill, build_parser
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.family import Family
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierNamespace, IdentifierType
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar, SevadarStatus

pytestmark = pytest.mark.unit


def _centre(session: Session, *, code: str = "MEL", state: str | None = "VIC") -> Centre:
    centre = Centre(name=f"Backfill {code}", code=code, state=state)
    session.add(centre)
    session.commit()
    session.refresh(centre)
    return centre


def _sangat(session: Session, centre_id: str, name: str) -> Sangat:
    row = Sangat(
        centre_id=centre_id,
        first_name=name,
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def test_backfill_preview_rolls_back_and_apply_is_idempotent(session: Session) -> None:
    centre = _centre(session)
    first = _sangat(session, centre.id, "First")
    second = _sangat(session, centre.id, "Second")
    session.add_all(
        [
            Sevadar(sangat_id=first.id, simsv1_sevadar_id=1020, status=SevadarStatus.PIPELINE),
            Sevadar(sangat_id=second.id, simsv1_sevadar_id=8589, status=SevadarStatus.CLOSED),
            Family(centre_id=centre.id),
        ]
    )
    session.commit()

    preview = _run_identifier_backfill(session, requested_code="MEL", apply=False)

    assert preview["mode"] == "preview"
    assert preview["totals"]["sangat"]["created"] == 2
    assert preview["totals"]["sevadar"]["created"] == 2
    assert preview["totals"]["family"]["created"] == 1
    assert session.exec(select(DatabaseCentre)).all() == []
    assert session.exec(select(ExternalIdentifierAlias)).all() == []
    assert session.exec(select(IdentifierNamespace)).all() == []

    applied = _run_identifier_backfill(session, requested_code="MEL", apply=True)
    sevadar_namespace = session.exec(
        select(IdentifierNamespace).where(IdentifierNamespace.entity_type == "sevadar")
    ).one()
    assert applied["mode"] == "apply"
    assert sevadar_namespace.next_sequence == 8590
    assert len(session.exec(select(AuditLog)).all()) == 5
    references = {
        alias.entity_uuid: alias.external_id
        for alias in session.exec(
            select(ExternalIdentifierAlias).where(ExternalIdentifierAlias.entity_type == "sevadar")
        ).all()
    }
    assert references[
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 1020)).one().id
    ].endswith("-000001")
    assert references[
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 8589)).one().id
    ].endswith("-000002")
    assert sevadar_namespace.writer_id is None
    assert sevadar_namespace.writer_epoch == 0
    assert sevadar_namespace.lease_id is None
    assert sevadar_namespace.lease_expires_at is None

    replay = _run_identifier_backfill(session, requested_code="MEL", apply=True)
    session.refresh(sevadar_namespace)
    assert replay["totals"]["sangat"]["existing"] == 2
    assert replay["totals"]["sevadar"]["existing"] == 2
    assert replay["totals"]["family"]["existing"] == 1
    assert sevadar_namespace.next_sequence == 8590
    assert len(session.exec(select(AuditLog)).all()) == 5


def test_backfill_rejects_invalid_state_without_writing(session: Session) -> None:
    _centre(session, state=None)

    with pytest.raises(CliError, match="invalid state"):
        _run_identifier_backfill(session, requested_code="MEL", apply=True)

    assert session.exec(select(DatabaseCentre)).all() == []
    assert session.exec(select(ExternalIdentifierAlias)).all() == []


def test_backfill_rejects_wrong_existing_namespace(session: Session) -> None:
    centre = _centre(session)
    sangat = _sangat(session, centre.id, "WrongNamespace")
    session.add(
        ExternalIdentifierAlias(
            source_system="sims",
            namespace="SGT-L8",
            identifier_type=IdentifierType.HUMAN_REF,
            entity_type="sangat",
            external_id="SGT-L8-000001",
            site_scope=centre.id,
            entity_uuid=sangat.id,
            valid_from=datetime.now(UTC),
        )
    )
    session.commit()

    with pytest.raises(CliError, match="wrong HUMAN_REF namespace"):
        _run_identifier_backfill(session, requested_code="MEL", apply=True)

    assert session.exec(select(DatabaseCentre)).all() == []


def test_backfill_cli_defaults_to_preview() -> None:
    args = build_parser().parse_args(["backfill-identifiers", "--database-centre", "mel"])

    assert args.database_centre == "MEL"
    assert args.apply is False
