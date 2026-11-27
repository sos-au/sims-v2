"""An imported SIMS card must not bypass the sync's identity checks on the roster."""

import pytest

from app.core.config import settings
from app.services.tour_allocation_candidates import candidates
from app.tests.test_tour_allocation_sources import _mirror
from app.tests.tour_eoi_support import make_centre, make_sevadar

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("owner_home", "card", "eligible"),
    [
        ("ADL", "000123", False),  # wait for sync, even for a not-yet-active profile
        ("ADL", "123", True),  # printed card is a string; do not strip leading zeroes
        ("MEL", "000123", True),  # hosting the feed does not make this person local
    ],
)
def test_interstate_eoi_only_checks_exact_card_in_actual_home(
    session, monkeypatch, owner_home, card, eligible
):
    monkeypatch.setattr(settings, "TOUR_EOI_LOCATION_CENTRES", "melbourne:MEL,adelaide:MEL")
    mel = make_centre(session, "MEL", "Melbourne")
    adl = make_centre(session, "ADL", "Adelaide")
    eoi = _mirror(session, mel, "adelaide", external_reference_id="000123", legacy_sevadar_id=123)
    person = make_sevadar(session, adl if owner_home == "ADL" else mel, 987, "Test", "Person")
    person.card_id = card
    session.add(person)
    session.commit()

    pool = candidates(session, "melbourne", submission_id=eoi.id)
    assert [(c.submission_id, c.sevadar_id) for c in pool] == ([(eoi.id, None)] if eligible else [])
