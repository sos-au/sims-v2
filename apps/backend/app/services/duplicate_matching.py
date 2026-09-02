"""Threshold configuration for duplicate matching."""

from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.system_setting import SystemSetting

GLOBAL_DUPLICATE_THRESHOLD_KEY = "duplicate_match_threshold"
DEFAULT_DUPLICATE_THRESHOLD = 80


def set_global_threshold(db: Session, value: int, actor_id: str | None = None) -> SystemSetting:
    if not 0 <= value <= 100:
        raise ValueError("duplicate match threshold must be between 0 and 100")
    setting = db.exec(
        select(SystemSetting).where(SystemSetting.key == GLOBAL_DUPLICATE_THRESHOLD_KEY)
    ).first()
    if setting is None:
        setting = SystemSetting(
            key=GLOBAL_DUPLICATE_THRESHOLD_KEY,
            value_int=value,
            created_by=actor_id,
            updated_by=actor_id,
        )
        db.add(setting)
    else:
        setting.value_int = value
        setting.updated_by = actor_id
    db.flush()
    return setting


def global_duplicate_threshold(db: Session) -> int:
    setting = db.exec(
        select(SystemSetting).where(SystemSetting.key == GLOBAL_DUPLICATE_THRESHOLD_KEY)
    ).first()
    return setting.value_int if setting is not None else DEFAULT_DUPLICATE_THRESHOLD


def effective_duplicate_threshold(db: Session, centre_id: str) -> int:
    centre = db.get(Centre, centre_id)
    if centre is None:
        raise ValueError("centre not found")
    if centre.duplicate_match_threshold is not None:
        return centre.duplicate_match_threshold
    return global_duplicate_threshold(db)
