"""SQLite migration contract for certificate manual-verification metadata."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect

from app.models.centre import Centre
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import CertificateType, Sevadar, SevadarCertificate, SevadarStatus

pytestmark = pytest.mark.integration


def test_certificate_verification_columns_exist_after_migrations(migrated_session) -> None:
    columns = {
        column["name"]: column
        for column in inspect(migrated_session.connection()).get_columns("sevadar_certificate")
    }

    assert columns["manually_verified"]["nullable"] is False
    assert columns["manually_verified_at"]["nullable"] is True
    assert columns["manually_verified_by"]["nullable"] is True


def test_certificate_verification_state_round_trips_on_migrated_sqlite(
    migrated_session,
) -> None:
    centre = Centre(name="Migration Centre", code="MIG", state="VIC")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Migration",
        last_name="Certificate",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.flush()
    certificate_type = CertificateType(
        centre_id=centre.id,
        name="Migration Certificate",
        code="MIGCERT",
    )
    migrated_session.add(certificate_type)
    migrated_session.flush()
    verified_at = datetime.now(UTC)
    certificate = SevadarCertificate(
        sevadar_id=sevadar.id,
        certificate_type_id=certificate_type.id,
        manually_verified=True,
        manually_verified_at=verified_at,
    )
    migrated_session.add(certificate)
    migrated_session.commit()

    stored = migrated_session.get(SevadarCertificate, certificate.id)
    assert stored is not None
    assert stored.manually_verified is True
    assert stored.manually_verified_at == verified_at
