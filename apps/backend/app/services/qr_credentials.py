"""Issue, resolve and revoke QR credentials stored as raw tokens."""

from __future__ import annotations

import base64
import binascii
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, text
from sqlmodel import Session, col, select

from app.models.centre import Centre
from app.models.id_card import IdCard, IdCardStatus
from app.models.qr_credential import (
    QrCredential,
    QrCredentialKind,
    QrCredentialRevocationReason,
    QrCredentialRevokeReason,
    QrCredentialStatus,
)
from app.models.sevadar import Sevadar
from app.services.audit_service import record_registered

TOKEN_BYTES = 32
RESOLUTION_WINDOW_SECONDS = 60
RESOLUTION_MAX_REQUESTS = 60


class QrCredentialError(ValueError):
    """Base error for QR credential operations."""


class QrCredentialNotFound(QrCredentialError):
    """No active credential exists for requested operation."""


@dataclass(frozen=True)
class IssuedQrCredential:
    credential: QrCredential
    token: str


def utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def legacy_card_number(token: str) -> str | None:
    """Extract non-secret numeric lookup value from legacy base64 QR tokens."""
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded).decode("utf-8")
    except binascii.Error:
        return None
    except UnicodeDecodeError:
        return None
    except ValueError:
        return None
    number = decoded.split(":", 1)[0]
    return number if number.isdigit() else None


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def check_resolution_rate_limit(
    db: Session,
    *,
    actor_id: str,
    centre_id: str,
    now: datetime | None = None,
) -> None:
    current = _aware(now or utc_now())
    window_start = current - timedelta(seconds=RESOLUTION_WINDOW_SECONDS)
    db.exec(select(Centre.id).where(Centre.id == centre_id).with_for_update()).first()
    attempts = db.execute(
        text(
            "SELECT COUNT(*) FROM audit_log "
            "WHERE entity_type = 'qr_credential' "
            "AND action IN ('qr_credential.preview', 'qr_credential.resolve', "
            "'qr_credential.resolve_rejected', 'qr_credential.check_out') "
            "AND created_by = :actor_id AND centre_id = :centre_id "
            "AND created_at > :window_start"
        ),
        {"actor_id": actor_id, "centre_id": centre_id, "window_start": window_start},
    ).scalar_one()
    if attempts >= RESOLUTION_MAX_REQUESTS:
        raise QrCredentialError("Too many QR resolution attempts")


def check_actor_resolution_rate_limit(
    db: Session, *, actor_id: str, now: datetime | None = None
) -> None:
    """Limit token-only preview attempts before token centre is known."""
    current = _aware(now or utc_now())
    window_start = current - timedelta(seconds=RESOLUTION_WINDOW_SECONDS)
    attempts = db.execute(
        text(
            "SELECT COUNT(*) FROM audit_log "
            "WHERE entity_type = 'qr_credential' "
            "AND action IN ('qr_credential.preview', 'qr_credential.resolve', "
            "'qr_credential.resolve_rejected') "
            "AND created_by = :actor_id AND created_at > :window_start"
        ),
        {"actor_id": actor_id, "window_start": window_start},
    ).scalar_one()
    if attempts >= RESOLUTION_MAX_REQUESTS:
        raise QrCredentialError("Too many QR resolution attempts")


def _record_lifecycle_event(
    db: Session,
    *,
    credential: QrCredential,
    action: str,
    actor_id: str | None,
    reason: str | None = None,
    old_token: str | None = None,
    new_token: str | None = None,
) -> None:
    record_registered(
        db,
        action=action,
        entity_type="qr_credential",
        entity_id=credential.id,
        actor_id=actor_id,
        centre_id=credential.centre_id,
        field="token",
        old_value=old_token,
        new_value=new_token,
        reason=reason,
    )


def _active_opaque(db: Session, sevadar_id: str, *, lock: bool = False) -> QrCredential | None:
    statement = (
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.kind == QrCredentialKind.OPAQUE,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .order_by(QrCredential.issued_at.desc())
    )
    if lock:
        statement = statement.with_for_update()
    return db.exec(statement).first()


def _active_legacy(db: Session, sevadar_id: str, *, lock: bool = False) -> list[QrCredential]:
    statement = select(QrCredential).where(
        QrCredential.sevadar_id == sevadar_id,
        QrCredential.kind == QrCredentialKind.LEGACY,
        QrCredential.status == QrCredentialStatus.ACTIVE,
    )
    if lock:
        statement = statement.with_for_update()
    return list(db.exec(statement).all())


def _safe_reason(reason: str) -> QrCredentialRevocationReason:
    if reason not in {item.value for item in QrCredentialRevokeReason}:
        raise QrCredentialError("Unsupported QR revocation reason")
    return QrCredentialRevocationReason(reason)


def active_qr_credential(db: Session, sevadar_id: str) -> QrCredential | None:
    return db.exec(
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .order_by(QrCredential.issued_at.desc())
    ).first()


def active_qr_credential_for_print(
    db: Session, *, sevadar_id: str, centre_id: str
) -> QrCredential | None:
    """Return the code to print for one centre: the newest active v1 or v2 code."""
    return db.exec(
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.centre_id == centre_id,
            col(QrCredential.kind).in_([QrCredentialKind.OPAQUE, QrCredentialKind.LEGACY]),
            QrCredential.status == QrCredentialStatus.ACTIVE,
            or_(QrCredential.expires_at.is_(None), QrCredential.expires_at > utc_now()),
        )
        .order_by(col(QrCredential.issued_at).desc())
        .limit(1)
    ).first()


def _lock_sevadar(db: Session, sevadar_id: str) -> None:
    if (
        db.exec(select(Sevadar.id).where(Sevadar.id == sevadar_id).with_for_update()).first()
        is None
    ):
        raise QrCredentialNotFound("Sevadar not found")


def issue_qr_credential(
    db: Session,
    *,
    sevadar_id: str,
    centre_id: str,
    actor_id: str | None,
    now: datetime | None = None,
) -> IssuedQrCredential:
    """Issue one opaque token and replace the prior opaque credential."""
    current = _aware(now or utc_now())
    _lock_sevadar(db, sevadar_id)
    previous = _active_opaque(db, sevadar_id, lock=True)
    legacy_credentials = _active_legacy(db, sevadar_id, lock=True)
    if previous is None and legacy_credentials:
        previous = legacy_credentials[0]
    token = new_token()
    credential = QrCredential(
        sevadar_id=sevadar_id,
        centre_id=centre_id,
        id_qr_code=token,
        kind=QrCredentialKind.OPAQUE,
        status=QrCredentialStatus.ACTIVE,
        active_key=sevadar_id,
        issued_at=current,
        replacement_for_id=previous.id if previous else None,
        created_by=actor_id,
        updated_by=actor_id,
    )
    if previous is not None:
        previous.status = QrCredentialStatus.REPLACED
        previous.revoked_at = current
        previous.revocation_reason = QrCredentialRevocationReason.REPLACED
        previous.active_key = None
        previous.updated_by = actor_id
        db.add(previous)
    for legacy in legacy_credentials:
        if legacy is previous:
            continue
        legacy.status = QrCredentialStatus.REPLACED
        legacy.revoked_at = current
        legacy.revocation_reason = QrCredentialRevocationReason.REPLACED
        legacy.updated_by = actor_id
        db.add(legacy)
    db.add(credential)
    db.flush()
    _record_lifecycle_event(
        db,
        credential=credential,
        action="qr_credential.issue",
        actor_id=actor_id,
        old_token=None,
        new_token=token,
    )
    return IssuedQrCredential(credential=credential, token=token)


def restorable_qr_pair(
    db: Session, sevadar_id: str, current: datetime
) -> tuple[QrCredential, QrCredential] | None:
    """The working code and the earlier code that undo would bring back, or None."""
    active = db.exec(
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .order_by(QrCredential.issued_at.desc())
    ).first()
    if active is None or active.replacement_for_id is None:
        return None
    previous = db.get(QrCredential, active.replacement_for_id)
    if (
        previous is None
        or previous.status != QrCredentialStatus.REPLACED
        or (previous.expires_at is not None and _aware(previous.expires_at) <= current)
    ):
        return None
    return active, previous


def can_restore_previous_qr_credential(db: Session, sevadar_id: str) -> bool:
    return restorable_qr_pair(db, sevadar_id, _aware(utc_now())) is not None


def restore_previous_qr_credential(
    db: Session,
    *,
    sevadar_id: str,
    actor_id: str | None,
    now: datetime | None = None,
) -> QrCredential:
    """Restore prior opaque credential without retrieving its token."""
    current = _aware(now or utc_now())
    _lock_sevadar(db, sevadar_id)
    pair = restorable_qr_pair(db, sevadar_id, current)
    if pair is None:
        raise QrCredentialNotFound("No previous QR credential to restore")
    active, previous = pair

    active.status = QrCredentialStatus.REVOKED
    active.revoked_at = current
    active.revocation_reason = QrCredentialRevocationReason.RESTORED_PREVIOUS
    active.active_key = None
    active.updated_by = actor_id
    db.add(active)
    db.flush()
    previous.status = QrCredentialStatus.ACTIVE
    previous.active_key = sevadar_id if previous.kind == QrCredentialKind.OPAQUE else None
    previous.revoked_at = None
    previous.replacement_for_id = None
    previous.revocation_reason = None
    previous.updated_by = actor_id
    db.add(previous)
    db.flush()
    _record_lifecycle_event(
        db,
        credential=previous,
        action="qr_credential.restore",
        actor_id=actor_id,
        reason="restored_previous",
    )
    return previous


def revoke_qr_credentials(
    db: Session,
    *,
    sevadar_id: str,
    actor_id: str | None,
    reason: str,
    now: datetime | None = None,
) -> int:
    """Revoke all active opaque and legacy credentials for one sevadar."""
    current = _aware(now or utc_now())
    safe_reason = _safe_reason(reason)
    _lock_sevadar(db, sevadar_id)
    credentials = db.exec(
        select(QrCredential).where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
    ).all()
    if not credentials:
        raise QrCredentialNotFound("No active QR credentials to revoke")
    for credential in credentials:
        credential.status = QrCredentialStatus.REVOKED
        credential.revoked_at = current
        credential.revocation_reason = safe_reason
        credential.active_key = None
        credential.updated_by = actor_id
        db.add(credential)
        _record_lifecycle_event(
            db,
            credential=credential,
            action="qr_credential.revoke",
            actor_id=actor_id,
            reason=safe_reason,
        )
    db.flush()
    return len(credentials)


def _credential_entity_is_resolvable(
    db: Session,
    *,
    credential: QrCredential,
    request_centre_id: str,
    allow_inactive_sevadar: bool = False,
) -> bool:
    """Active sangats may resolve; previews may show an inactive sevadar."""
    from app.services.sevadar_centre import sevadar_may_operate_at

    status_clause = "" if allow_inactive_sevadar else "AND s.status = 'Active' "
    entity = db.execute(
        text(
            "SELECT 1 FROM sevadar AS s JOIN sangat AS m ON m.id = s.sangat_id "
            "WHERE s.id = :sevadar_id "
            f"{status_clause}"
            "AND m.status = 'ACTIVE'"
        ),
        {"sevadar_id": credential.sevadar_id},
    ).first()
    if entity is None:
        return False
    return sevadar_may_operate_at(db, sevadar_id=credential.sevadar_id, centre_id=request_centre_id)


def resolve_qr_credential(
    db: Session,
    *,
    token: str,
    centre_id: str,
    actor_id: str | None = None,
    now: datetime | None = None,
    lock: bool = False,
    allow_inactive_sevadar: bool = False,
) -> QrCredential | None:
    """Resolve one active credential for check-in at ``centre_id``.

    Tokens are stored and matched exactly. The request centre may be home or an active placement.
    """
    current = _aware(now or utc_now())
    statement = select(QrCredential).where(QrCredential.id_qr_code == token)
    if lock:
        statement = statement.with_for_update()
    credential = db.exec(statement).first()
    if credential is None or credential.status != QrCredentialStatus.ACTIVE:
        return None
    if _aware(credential.issued_at) > current:
        return None
    if not _credential_entity_is_resolvable(
        db,
        credential=credential,
        request_centre_id=centre_id,
        allow_inactive_sevadar=allow_inactive_sevadar,
    ):
        return None
    if credential.expires_at is not None and _aware(credential.expires_at) <= current:
        credential.status = QrCredentialStatus.EXPIRED
        credential.revoked_at = current
        credential.revocation_reason = QrCredentialRevocationReason.EXPIRED
        credential.active_key = None
        db.add(credential)
        if actor_id is not None:
            _record_lifecycle_event(
                db,
                credential=credential,
                action="qr_credential.expire",
                actor_id=actor_id,
                reason="expired",
            )
        return None
    return credential


REVOKED_SCAN_MESSAGE = "Card revoked. Please see the admin office for details."
REPLACED_SCAN_MESSAGE = (
    "This card has been replaced and is no longer active. Please return it to the admin office."
)
_REVOKED_ROW_STATUSES = {IdCardStatus.REVOKED.value, IdCardStatus.RETURNED.value}
_REPLACED_ROW_STATUSES = {
    IdCardStatus.DAMAGED_RETURNED.value,
    IdCardStatus.LOST.value,
    IdCardStatus.REPLACED.value,
    IdCardStatus.CANCELLED.value,
}


def inactive_code_message(
    db: Session, *, token: str, centre_id: str, allow_inactive_sevadar: bool = False
) -> str | None:
    """Return the approved scan message for a closed card's code, or None for a plain 404.

    The message carries no personal data, so it is safe to show to anyone who scans.
    """
    credential = db.exec(select(QrCredential).where(QrCredential.id_qr_code == token)).first()
    if credential is None:
        return None
    if not _credential_entity_is_resolvable(
        db,
        credential=credential,
        request_centre_id=centre_id,
        allow_inactive_sevadar=allow_inactive_sevadar,
    ):
        return None
    row_status = db.exec(
        select(IdCard.status)
        .where(IdCard.qr_credential_id == credential.id)
        .order_by(col(IdCard.issued_at).desc(), col(IdCard.created_at).desc())
        .limit(1)
    ).first()
    row_value = getattr(row_status, "value", row_status)
    if row_value in _REVOKED_ROW_STATUSES:
        return REVOKED_SCAN_MESSAGE
    if credential.status == QrCredentialStatus.REPLACED or row_value in _REPLACED_ROW_STATUSES:
        return REPLACED_SCAN_MESSAGE
    return None


def has_revertible_qr_credential(db: Session, sevadar_id: str) -> bool:
    active = db.exec(
        select(QrCredential)
        .where(
            QrCredential.sevadar_id == sevadar_id,
            QrCredential.status == QrCredentialStatus.ACTIVE,
        )
        .order_by(QrCredential.issued_at.desc())
    ).first()
    if active is None or active.replacement_for_id is None:
        return False
    previous = db.get(QrCredential, active.replacement_for_id)
    return previous is not None and previous.status == QrCredentialStatus.REPLACED
