from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.models.centre import Centre
from app.models.database_centre import DatabaseCentre
from app.services.identifiers import (
    DatabaseCentreNotConfigured,
    database_centre_id,
    database_centre_state,
)


@pytest.mark.unit
def test_database_centre_is_singleton_and_accessors_validate(session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.commit()

    with pytest.raises(DatabaseCentreNotConfigured) as unset:
        database_centre_id(session)
    assert unset.value.table_absent is False

    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()

    assert database_centre_id(session) == centre.id
    assert database_centre_state(session) == "VIC"

    session.add(DatabaseCentre(centre_id=centre.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


@pytest.mark.unit
def test_database_centre_state_requires_state(session: Session) -> None:
    centre = Centre(name="Unconfigured", code="UNC", state=None)
    session.add(centre)
    session.add(DatabaseCentre(centre_id=centre.id))
    session.commit()

    with pytest.raises(DatabaseCentreNotConfigured, match="valid centre state"):
        database_centre_state(session)


@pytest.mark.integration
def test_database_centre_foreign_key_blocks_centre_delete(migrated_session: Session) -> None:
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    migrated_session.add(DatabaseCentre(centre_id=centre.id))
    migrated_session.commit()

    migrated_session.delete(centre)
    with pytest.raises(IntegrityError):
        migrated_session.commit()
