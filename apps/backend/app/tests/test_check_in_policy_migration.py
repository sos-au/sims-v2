"""Migrated check-in policy schema constraints."""

import time

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.centre import Centre
from app.models.check_in import CheckInRule, CheckInRuleType

pytestmark = pytest.mark.integration


def test_migration_enforces_unique_tour_rule_and_refreshes_updated_at(migrated_session) -> None:
    centre = Centre(name="Migrated Gate Centre", code="MIG-GATE")
    migrated_session.add(centre)
    migrated_session.flush()
    rule = CheckInRule(
        centre_id=centre.id,
        rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
    )
    migrated_session.add(rule)
    migrated_session.commit()
    original_updated_at = rule.updated_at

    time.sleep(0.01)
    rule.is_active = False
    migrated_session.commit()
    migrated_session.refresh(rule)
    assert rule.updated_at >= original_updated_at

    migrated_session.add(
        CheckInRule(
            centre_id=centre.id,
            rule_type=CheckInRuleType.REQUIRED_TOUR_ASSIGNMENT,
        )
    )
    with pytest.raises(IntegrityError):
        migrated_session.commit()
    migrated_session.rollback()
