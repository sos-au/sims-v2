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
from app.services.identifiers import IdentifierError, allocate_human_reference_for_request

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
    ].endswith("-001020")
    assert references[
        session.exec(select(Sevadar).where(Sevadar.simsv1_sevadar_id == 8589)).one().id
    ].endswith("-008589")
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


def _sevadar_references(session: Session) -> dict[str, str]:
    aliases = session.exec(
        select(ExternalIdentifierAlias).where(ExternalIdentifierAlias.entity_type == "sevadar")
    ).all()
    return {alias.entity_uuid: alias.external_id for alias in aliases}


def test_backfill_gives_v1_sevadars_their_v1_number(session: Session) -> None:
    centre = _centre(session, code="XXX")
    early = Sevadar(sangat_id=_sangat(session, centre.id, "Early").id)
    low = Sevadar(sangat_id=_sangat(session, centre.id, "Low").id, simsv1_sevadar_id=1020)
    high = Sevadar(sangat_id=_sangat(session, centre.id, "High").id, simsv1_sevadar_id=8589)
    session.add_all([early, low, high])
    session.commit()

    applied = _run_identifier_backfill(session, requested_code="XXX", apply=True)
    later = Sevadar(sangat_id=_sangat(session, centre.id, "Later").id)
    session.add(later)
    session.commit()
    later_alias = allocate_human_reference_for_request(
        session,
        entity_type="sevadar",
        entity_uuid=later.id,
        centre_id=centre.id,
        writer_id="request-writer",
    )
    session.commit()
    sevadar_audit = select(AuditLog).where(AuditLog.entity_type == "sevadar")
    audit_rows = len(session.exec(sevadar_audit).all())
    replay = _run_identifier_backfill(session, requested_code="XXX", apply=True)

    assert applied["next_sequence"]["sevadar"] == 8591
    assert later_alias.external_id == "SVD-XXX-008591"
    assert _sevadar_references(session) == {
        low.id: "SVD-XXX-001020",
        high.id: "SVD-XXX-008589",
        early.id: "SVD-XXX-008590",
        later.id: "SVD-XXX-008591",
    }
    assert replay["totals"]["sevadar"] == {"total": 4, "created": 0, "existing": 4}
    assert replay["next_sequence"]["sevadar"] == 8592
    assert len(session.exec(sevadar_audit).all()) == audit_rows


def test_second_backfill_never_lowers_an_existing_counter(session: Session) -> None:
    centre = _centre(session, code="XXX")
    first = Sevadar(sangat_id=_sangat(session, centre.id, "First").id)
    session.add(first)
    session.commit()
    _run_identifier_backfill(session, requested_code="XXX", apply=True)
    early = Sevadar(sangat_id=_sangat(session, centre.id, "Early").id)
    low = Sevadar(sangat_id=_sangat(session, centre.id, "Low").id, simsv1_sevadar_id=1020)
    high = Sevadar(sangat_id=_sangat(session, centre.id, "High").id, simsv1_sevadar_id=8589)
    session.add_all([early, low, high])
    session.commit()

    report = _run_identifier_backfill(session, requested_code="XXX", apply=True)
    counter = session.exec(
        select(IdentifierNamespace.next_sequence).where(
            IdentifierNamespace.entity_type == "sevadar"
        )
    ).one()
    later = Sevadar(sangat_id=_sangat(session, centre.id, "Later").id)
    session.add(later)
    session.commit()
    later_alias = allocate_human_reference_for_request(
        session,
        entity_type="sevadar",
        entity_uuid=later.id,
        centre_id=centre.id,
        writer_id="request-writer",
    )

    assert report["next_sequence"]["sevadar"] == 8591
    assert counter == 8591
    assert later_alias.external_id == "SVD-XXX-008591"
    assert _sevadar_references(session) == {
        first.id: "SVD-XXX-000001",
        low.id: "SVD-XXX-001020",
        high.id: "SVD-XXX-008589",
        early.id: "SVD-XXX-008590",
        later.id: "SVD-XXX-008591",
    }


def test_backfill_stops_on_invalid_v1_number_without_writing(session: Session) -> None:
    centre = _centre(session, code="XXX")
    session.add(Sevadar(sangat_id=_sangat(session, centre.id, "Zero").id, simsv1_sevadar_id=0))
    session.commit()

    with pytest.raises(IdentifierError, match="v1 sevadar number 0 "):
        _run_identifier_backfill(session, requested_code="XXX", apply=True)

    assert session.exec(select(DatabaseCentre)).all() == []
    assert session.exec(select(ExternalIdentifierAlias)).all() == []
    assert session.exec(select(IdentifierNamespace)).all() == []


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
