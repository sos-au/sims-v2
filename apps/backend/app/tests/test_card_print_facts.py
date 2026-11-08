"""Print facts on card rows: download format and reprint flag match the mark-printed rules."""

from __future__ import annotations

import pytest
from sqlalchemy import event
from sqlmodel import Session

from app.core.time import utc_now
from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.models.id_card import (
    IdCard,
    IdCardEvent,
    IdCardEventSource,
    IdCardEventType,
    IdCardOutputFormat,
    IdCardRead,
    IdCardStatus,
    PrintFormat,
)
from app.services import id_cards
from app.services.id_cards import get_id_card_detail, list_id_cards
from app.tests.card_helpers import download_card, make_sevadar_with_card, v1_print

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
    for number in range(8):
        _, card = make_sevadar_with_card(
            session, centre, first_name=f"Facts{number}", simsv1_sevadar_id=7100 + number
        )
        cards.append(card)
    download_card(session, cards[1], IdCardOutputFormat.PAPER_PDF)
    download_card(session, cards[2], IdCardOutputFormat.BADGY_XLSX)
    _mark_counted(session, cards[2])
    download_card(session, cards[2], IdCardOutputFormat.PAPER_PDF)
    v1_print(session, cards[3])
    download_card(session, cards[5], IdCardOutputFormat.BADGY_XLSX)
    download_card(session, cards[6], IdCardOutputFormat.PAPER_PDF)
    _mark_counted(session, cards[6])
    download_card(session, cards[7], IdCardOutputFormat.PAPER_PDF)
    download_card(session, cards[7], IdCardOutputFormat.BADGY_XLSX)
    return cards


def test_list_facts_match_the_per_card_rules(session: Session) -> None:
    centre = _centre(session, "PF1")
    cards = _cards(session, centre)

    listed = {
        item.id: item
        for item in list_id_cards(session, allowed_centres=None, centre_id=centre.id).items
    }

    assert len(listed) == 8
    for card in cards:
        item = listed[card.id]
        expected_format = id_cards._downloaded_format(session, card_id=card.id)
        expected_before = id_cards._previous_print(session, sevadar_id=card.sevadar_id) is not None
        assert item.download_format == expected_format
        assert item.printed_before == expected_before
        detail = get_id_card_detail(session, card.id)
        assert detail.download_format == expected_format
        assert detail.printed_before == expected_before
    expected = [
        (None, False),  # no download
        (PrintFormat.PDF, False),  # PDF not yet marked
        (PrintFormat.PDF, True),  # Badgy marked, then a newer PDF
        (None, True),  # v1 print only
        (None, False),  # never printed
        (PrintFormat.BADGY, False),  # uncounted Badgy download
        (None, True),  # download followed by a print mark, nothing newer
        (PrintFormat.BADGY, False),  # PDF then Badgy, newest wins
    ]
    assert [(listed[c.id].download_format, listed[c.id].printed_before) for c in cards] == expected


def test_closed_row_has_no_download_format(session: Session) -> None:
    centre = _centre(session, "PF3")
    _, card = make_sevadar_with_card(session, centre, simsv1_sevadar_id=7400)
    download_card(session, card, IdCardOutputFormat.PAPER_PDF)
    card.status = IdCardStatus.REVOKED
    card.active_key = None
    session.add(card)
    session.commit()

    item = list_id_cards(session, allowed_centres=None, centre_id=centre.id).items[0]

    assert item.download_format is None
    assert get_id_card_detail(session, card.id).download_format is None


def _count_queries(session: Session, centre: Centre) -> tuple[int, list[IdCardRead]]:
    statements: list[str] = []

    def _record(*args: object) -> None:
        statements.append(str(args[2]))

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
        download_card(session, card, IdCardOutputFormat.PAPER_PDF)
    session.expire_all()
    few, _ = _count_queries(session, centre)

    for number in range(8):
        _, card = make_sevadar_with_card(
            session, centre, first_name=f"Many{number}", simsv1_sevadar_id=7300 + number
        )
        download_card(session, card, IdCardOutputFormat.BADGY_XLSX)
        v1_print(session, card)
    session.expire_all()
    many, items = _count_queries(session, centre)

    assert len(items) == 10
    assert many == few
