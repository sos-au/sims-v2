"""Plan 13 signed Tour EOI source intake coverage."""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.routes.tour import create_cycle, register_source, stage_bundle
from app.models.centre import Centre
from app.models.tour import (
    TourCycleCreate,
    TourEoiBundle,
    TourEoiBundleCreate,
    TourEoiBundleStatus,
    TourEoiResponse,
    TourEoiSource,
    TourEoiSourceCreate,
    TourSignatureAlgorithm,
)
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.services.auth import EffectiveAccess
from app.services.tour_source import payload_bytes, signing_bytes

pytestmark = [pytest.mark.integration, pytest.mark.regression]


def _access(centre_id: str) -> EffectiveAccess:
    return EffectiveAccess(
        national_permissions=frozenset(),
        centre_permissions={centre_id: frozenset({"tour.read", "tour.manage"})},
        role_names=("CENTRE_ADMIN",),
        is_national=False,
    )


def _cycle(session: Session):
    centre = Centre(name="Melbourne", code="MEL", state="VIC")
    session.add(centre)
    session.commit()
    operator = User(id="operator-1", username="operator-1")
    session.add(operator)
    role = session.exec(select(RoleModel).where(RoleModel.name == "NATIONAL_ADMIN")).one()
    session.add(UserCentreRole(user_id=operator.id, role_id=role.id, centre_id=None))
    session.commit()
    cycle = create_cycle(
        db=session,
        current_user=operator,
        access=_access(centre.id),
        body=TourCycleCreate(
            centre_id=centre.id,
            name="Master Tour 2027",
            cycle_year=2027,
            eoi_open_at=datetime(2027, 1, 1, tzinfo=UTC),
            eoi_close_at=datetime(2027, 2, 1, tzinfo=UTC),
            attendance_cutoff_at=datetime(2027, 2, 15, tzinfo=UTC),
        ),
    )
    return centre, cycle, operator, _access(centre.id)


def _bundle(
    cycle_id: str,
    source_id: str,
    private_key: Ed25519PrivateKey,
    *,
    bundle_id: str,
    sequence: int,
    previous: int | None,
    response_key: str | None = None,
) -> TourEoiBundleCreate:
    bundle = TourEoiBundleCreate(
        cycle_id=cycle_id,
        source_id=source_id,
        bundle_id=bundle_id,
        issuer_namespace="google-form",
        form_namespace="master-tour-2027",
        key_id="key-1",
        algorithm=TourSignatureAlgorithm.ED25519,
        canonicalisation_version="RFC8785-1",
        source_sequence=sequence,
        previous_sequence=previous,
        payload_sha256="0" * 64,
        signature="placeholder",
        responses=[
            TourEoiResponse(
                response_key=response_key or f"response-{sequence}",
                revision=1,
                name="Test Sevadar",
                submitted_at="2027-01-02T00:00:00Z",
            )
        ],
    )
    payload_hash = hashlib.sha256(payload_bytes(bundle)).hexdigest()
    bundle = bundle.model_copy(update={"payload_sha256": payload_hash})
    signature = base64.b64encode(private_key.sign(signing_bytes(bundle))).decode()
    return bundle.model_copy(update={"signature": signature})


def test_signed_bundle_is_staged_idempotently_and_gaps_quarantine(
    migrated_session: Session,
) -> None:
    centre, cycle, operator, access = _cycle(migrated_session)
    private_key = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(
        private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()
    source = register_source(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=TourEoiSourceCreate(
            issuer_namespace="google-form",
            form_namespace="master-tour-2027",
            key_id="key-1",
            algorithm=TourSignatureAlgorithm.ED25519,
            canonicalisation_version="RFC8785-1",
            public_key=public_key,
        ),
    )
    first = _bundle(
        cycle.id, source.id, private_key, bundle_id="bundle-1", sequence=1, previous=None
    )

    staged = stage_bundle(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=first,
    )
    assert staged.status == TourEoiBundleStatus.STAGED
    assert staged.row_count == 1

    replay = stage_bundle(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=first,
    )
    assert replay.id == staged.id

    stale = _bundle(
        cycle.id, source.id, private_key, bundle_id="bundle-stale", sequence=1, previous=None
    )
    with pytest.raises(HTTPException, match="QUARANTINED"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=stale,
        )

    wrong_predecessor = _bundle(
        cycle.id,
        source.id,
        private_key,
        bundle_id="bundle-wrong-previous",
        sequence=2,
        previous=None,
    )
    with pytest.raises(HTTPException, match="QUARANTINED"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=wrong_predecessor,
        )

    changed = _bundle(
        cycle.id,
        source.id,
        private_key,
        bundle_id="bundle-1",
        sequence=1,
        previous=None,
        response_key="response-changed",
    )
    with pytest.raises(HTTPException, match="CONFLICT"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=changed,
        )
    with pytest.raises(HTTPException, match="CONFLICT"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=changed,
        )
    conflict_receipt = migrated_session.exec(
        select(TourEoiBundle).where(TourEoiBundle.status == TourEoiBundleStatus.CONFLICT)
    ).one()
    assert conflict_receipt.bundle_id == "bundle-1"

    gap = _bundle(cycle.id, source.id, private_key, bundle_id="bundle-3", sequence=3, previous=2)
    with pytest.raises(HTTPException, match="SEQUENCE_GAP"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=gap,
        )

    gap_receipt = migrated_session.exec(
        select(TourEoiBundle).where(TourEoiBundle.bundle_id == "bundle-3")
    ).one()
    assert gap_receipt.status == TourEoiBundleStatus.SEQUENCE_GAP

    second = _bundle(cycle.id, source.id, private_key, bundle_id="bundle-2", sequence=2, previous=1)
    stage_bundle(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=second,
    )
    resumed = stage_bundle(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=gap,
    )
    assert resumed.id == gap_receipt.id
    assert resumed.status == TourEoiBundleStatus.STAGED


def test_invalid_signature_is_quarantined_without_cursor_advance(
    migrated_session: Session,
) -> None:
    centre, cycle, operator, access = _cycle(migrated_session)
    private_key = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(
        private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()
    source = register_source(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=TourEoiSourceCreate(
            issuer_namespace="google-form",
            form_namespace="master-tour-2027",
            key_id="key-1",
            public_key=public_key,
        ),
    )
    valid = _bundle(
        cycle.id, source.id, private_key, bundle_id="bundle-invalid", sequence=1, previous=None
    )
    invalid = valid.model_copy(update={"signature": "not-a-signature"})

    with pytest.raises(HTTPException, match="QUARANTINED"):
        stage_bundle(
            db=migrated_session,
            current_user=operator,
            access=access,
            cycle_id=cycle.id,
            body=invalid,
        )

    migrated_session.expire_all()
    stored_source = migrated_session.get(TourEoiSource, source.id)
    assert stored_source.last_staged_sequence == 0
    stored_bundle = migrated_session.exec(
        select(TourEoiBundle).where(TourEoiBundle.bundle_id == "bundle-invalid")
    ).one()
    assert stored_bundle.status == TourEoiBundleStatus.QUARANTINED


def test_source_key_rotation_preserves_source_identity(migrated_session: Session) -> None:
    centre, cycle, operator, access = _cycle(migrated_session)
    first_key = Ed25519PrivateKey.generate()
    first_public_key = base64.b64encode(
        first_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()
    source = register_source(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=TourEoiSourceCreate(
            issuer_namespace="google-form",
            form_namespace="master-tour-2027",
            key_id="key-1",
            public_key=first_public_key,
        ),
    )
    second_key = Ed25519PrivateKey.generate()
    second_public_key = base64.b64encode(
        second_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode()

    rotated = register_source(
        db=migrated_session,
        current_user=operator,
        access=access,
        cycle_id=cycle.id,
        body=TourEoiSourceCreate(
            issuer_namespace="google-form",
            form_namespace="master-tour-2027",
            key_id="key-2",
            public_key=second_public_key,
        ),
    )

    assert rotated.id == source.id
    assert rotated.key_id == "key-2"
    assert rotated.last_staged_sequence == 0
