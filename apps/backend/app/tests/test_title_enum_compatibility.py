"""Compatibility coverage for persisted sangat title enum values."""

import pytest
from sqlalchemy import text

from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat, TitleEnum

pytestmark = pytest.mark.integration


def test_sangat_title_reads_legacy_persisted_value(migrated_session):
    centre = Centre(name="Title Centre", code="TITLE", state="VIC")
    migrated_session.add(centre)
    migrated_session.commit()

    sangat = Sangat(
        centre_id=centre.id,
        first_name="Asha",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
        title=TitleEnum.MR,
    )
    migrated_session.add(sangat)
    migrated_session.commit()

    stored_title = migrated_session.execute(
        text("SELECT title FROM sangat WHERE id = :id"),
        {"id": sangat.id},
    ).scalar_one()
    assert stored_title == "MR"

    migrated_session.expire_all()

    loaded = migrated_session.get(Sangat, sangat.id)
    assert loaded is not None
    assert loaded.title is TitleEnum.MR
