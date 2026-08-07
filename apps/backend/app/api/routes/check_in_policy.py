"""Centre check-in gate configuration endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import (
    CurrentAccess,
    CurrentUser,
    SessionDep,
    allowed_centre_ids_for_permission,
    require_permission,
)
from app.core.time import utc_now
from app.models.check_in import CheckInRule, CheckInRuleRead, CheckInRuleUpsert
from app.models.sevadar import CertificateType
from app.services import audit_service

router = APIRouter(prefix="/check-in-rules", tags=["check-in-policy"])


def _audit_values(db: SessionDep, rule: CheckInRule) -> dict[str, object]:
    certificate_type = (
        db.get(CertificateType, rule.certificate_type_id) if rule.certificate_type_id else None
    )
    return {
        "rule_type": rule.rule_type.value,
        "certificate_type_code": certificate_type.code if certificate_type else None,
        "is_active": rule.is_active,
        "effective_from": rule.effective_from,
        "effective_to": rule.effective_to,
    }


def _read(db: SessionDep, rule: CheckInRule) -> CheckInRuleRead:
    certificate_type = (
        db.get(CertificateType, rule.certificate_type_id) if rule.certificate_type_id else None
    )
    return CheckInRuleRead(
        id=rule.id,
        centre_id=rule.centre_id,
        rule_type=rule.rule_type,
        certificate_type_id=rule.certificate_type_id,
        certificate_type_name=certificate_type.name if certificate_type else None,
        certificate_type_code=certificate_type.code if certificate_type else None,
        is_active=rule.is_active,
        effective_from=rule.effective_from,
        effective_to=rule.effective_to,
    )


@router.get(
    "",
    response_model=list[CheckInRuleRead],
    dependencies=[Depends(require_permission("check_in_policy.manage"))],
)
def list_check_in_rules(
    *,
    db: SessionDep,
    access: CurrentAccess,
    centre_id: str = Query(min_length=1, max_length=36),
    include_inactive: bool = Query(default=True),
) -> list[CheckInRuleRead]:
    allowed_centre_ids_for_permission(access, "check_in_policy.manage", centre_id)
    statement = select(CheckInRule).where(CheckInRule.centre_id == centre_id)
    if not include_inactive:
        statement = statement.where(CheckInRule.is_active == True)  # noqa: E712
    rules = db.exec(statement.order_by(CheckInRule.rule_type, CheckInRule.effective_from)).all()
    return [_read(db, rule) for rule in rules]


@router.put(
    "",
    response_model=CheckInRuleRead,
    dependencies=[Depends(require_permission("check_in_policy.manage"))],
)
def upsert_check_in_rule(
    *,
    db: SessionDep,
    current_user: CurrentUser,
    access: CurrentAccess,
    body: CheckInRuleUpsert,
) -> CheckInRuleRead:
    allowed_centre_ids_for_permission(access, "check_in_policy.manage", body.centre_id)
    if body.certificate_type_id:
        certificate_type = db.get(CertificateType, body.certificate_type_id)
        if certificate_type is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Certificate type not found"
            )
        if certificate_type.centre_id != body.centre_id or not certificate_type.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Certificate type must be active and belong to this centre",
            )
    statement = select(CheckInRule).where(
        CheckInRule.centre_id == body.centre_id,
        CheckInRule.rule_type == body.rule_type,
        CheckInRule.certificate_type_id == body.certificate_type_id,
    )
    values = body.model_dump()
    rule = db.exec(statement).first()
    old_values = _audit_values(db, rule) if rule is not None else None
    if rule is None:
        rule = CheckInRule(**values, created_by=current_user.id, updated_by=current_user.id)
    else:
        for field, value in values.items():
            setattr(rule, field, value)
        rule.updated_by = current_user.id
        rule.updated_at = utc_now()
    db.add(rule)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        rule = db.exec(statement).first()
        if rule is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Check-in rule was updated by another request",
            ) from exc
        old_values = _audit_values(db, rule)
        for field, value in values.items():
            setattr(rule, field, value)
        rule.updated_by = current_user.id
        rule.updated_at = utc_now()
        db.add(rule)
        db.flush()
    audit_service.record_registered(
        db,
        action="check_in_policy.upsert",
        entity_type="check_in_rule",
        entity_id=rule.id,
        actor_id=current_user.id,
        centre_id=rule.centre_id,
        field="policy",
        old_value=old_values,
        new_value=_audit_values(db, rule),
    )
    db.commit()
    db.refresh(rule)
    return _read(db, rule)
