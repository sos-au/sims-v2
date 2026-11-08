"""Print facts on card rows: download format and reprint flag match the mark-printed rules."""

from __future__ import annotations

import pytest
from sqlalchemy import event
from sqlmodel import Session

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import IdCard, IdCardOutputFormat, IdCardRead
from app.models.sevadar import SevadarStatus
from app.services import id_cards
from app.services.id_cards import get_id_card_detail, list_id_cards
from app.tests.card_helpers import make_sevadar_with_card
from app.tests.test_card_print_marking import _download, _v1_print

pytestmark = [pytest.mark.unit]


def _centre(session: Session, code: str) -> Centre:
    centre = Centre(name=f"Centre {code}", code=code, state="VIC")
    session.add(centre)
    session.flush()
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()
    session.refresh(centre)
    return centre


def _mark_counted(session: Session, card: IdCard) -> None:
    from app.core.time import utc_now
    from app.models.id_card import IdCardEvent, IdCardEventSource, IdCardEventType

    session.add(
        IdCardEvent(
            id_card_id=card.id,
            centre_id=card.centre_id,
            event_type=IdCardEventType.MARKED_PRINTED,
            source=IdCardEventSource.MIGRATION,
            occurred_at=utc_now(),
        )
    )
    session.commit()


def _cards(session: Session, centre: Centre) -> list[IdCard]:
    cards: list[IdCard] = []
    for number in range(5):
        _, card = make_sevadar_with_card(
            session, centre, first_name=f"Facts{number}", simsv1_sevadar_id=7100 + number
        )
        cards.append(card)
    _download(session, cards[1], IdCardOutputFormat.PAPER_PDF)
    _download(session, cards[2], IdCardOutputFormat.BADGY_XLSX)
    _mark_counted(session, cards[2])
    _download(session, cards[2], IdCardOutputFormat.PAPER_PDF)
    _v1_print(session, cards[3])
    return cards


def test_list_facts_match_the_per_card_rules(session: Session) -> None:
    centre = _centre(session, "PF1")
    cards = _cards(session, centre)

    listed = {
        item.id: item
        for item in list_id_cards(session, allowed_centres=None, centre_id=centre.id).items
    }

    assert len(listed) == 5
    for card in cards:
        item = listed[card.id]
        expected_format = id_cards._downloaded_format(session, card_id=card.id)
        expected_before = id_cards._previous_print(session, sevadar_id=card.sevadar_id) is not None
        assert item.download_format == expected_format
        assert item.printed_before == expected_before
        detail = get_id_card_detail(session, card.id)
        assert detail.download_format == expected_format
        assert detail.printed_before == expected_before
    assert listed[cards[0].id].download_format is None
    assert listed[cards[1].id].download_format is not None
    assert listed[cards[2].id].download_format is not None
    assert listed[cards[2].id].printed_before is True
    assert listed[cards[3].id].printed_before is True
    assert listed[cards[4].id].printed_before is False


def _count_queries(session: Session, centre: Centre) -> tuple[int, list[IdCardRead]]:
    statements: list[str] = []

    def _record(conn, cursor, statement, *args):  # type: ignore[no-untyped-def]
        statements.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        items = list_id_cards(session, allowed_centres=None, centre_id=centre.id).items
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return len(statements), items


def test_list_query_count_does_not_grow_with_rows(session: Session) -> None:
    centre = _centre(session, "PF2")
    for number in range(2):
        _, card = make_sevadar_with_card(
            session, centre, first_name=f"Few{number}", simsv1_sevadar_id=7200 + number
        )
        _download(session, card, IdCardOutputFormat.PAPER_PDF)
    session.expire_all()
    few, _ = _count_queries(session, centre)

    for number in range(8):
        _, card = make_sevadar_with_card(
            session,
            centre,
            first_name=f"Many{number}",
            simsv1_sevadar_id=7300 + number,
            status=SevadarStatus.ACTIVE,
        )
        _download(session, card, IdCardOutputFormat.BADGY_XLSX)
        _v1_print(session, card)
    session.expire_all()
    many, items = _count_queries(session, centre)

    assert len(items) == 10
    assert many == few
