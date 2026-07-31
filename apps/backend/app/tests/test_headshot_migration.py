"""Migrated-schema provenance constraints."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from app.models.file import File

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def test_migrated_schema_rejects_duplicate_derivative_variant(migrated_session) -> None:
    master = File(
        entity_type="member",
        entity_id="member-1",
        document_type="profile_photo",
        storage_key="member/master.jpg",
        content_type="image/jpeg",
        variant="master",
    )
    migrated_session.add(master)
    migrated_session.commit()

    first = File(
        entity_type="member",
        entity_id="member-1",
        document_type="profile_photo_thumbnail",
        storage_key="member/thumbnail.jpg",
        content_type="image/jpeg",
        variant="thumbnail",
        source_file_id=master.id,
    )
    migrated_session.add(first)
    migrated_session.commit()

    duplicate = File(
        entity_type="member",
        entity_id="member-1",
        document_type="profile_photo_thumbnail",
        storage_key="member/thumbnail-duplicate.jpg",
        content_type="image/jpeg",
        variant="thumbnail",
        source_file_id=master.id,
    )
    migrated_session.add(duplicate)
    with pytest.raises(IntegrityError):
        migrated_session.commit()

    migrated_session.rollback()
    invalid_source = File(
        entity_type="member",
        entity_id="member-1",
        document_type="profile_photo_profile",
        storage_key="member/profile.jpg",
        content_type="image/jpeg",
        variant="profile",
        source_file_id="missing-master",
    )
    migrated_session.add(invalid_source)
    with pytest.raises((IntegrityError, OperationalError)):
        migrated_session.commit()

    migrated_session.rollback()
    migrated_session.delete(master)
    with pytest.raises((IntegrityError, OperationalError)):
        migrated_session.commit()
