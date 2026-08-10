"""Sangat identity helpers — duplicate detection for create/update."""

from __future__ import annotations

from sqlalchemy import text
from sqlmodel import Session

from app.services.people_search import _digits, _normalise_phone_sql


def find_duplicate_sangat_id(
    db: Session,
    *,
    centre_id: str,
    first_name: str | None,
    last_name: str | None,
    mobile: str | None,
    exclude_sangat_id: str | None = None,
) -> str | None:
    """Return an active sangat id with the same centre + name + mobile combo.

    Names compare case-insensitively after trim. Mobiles compare digits-only so
    ``0400 111 222`` matches ``0400111222``. Empty mobile only matches empty.
    Soft-deleted rows are ignored.
    """
    fn = str(first_name or "").strip().lower()
    ln = str(last_name or "").strip().lower()
    mobile_digits = _digits(str(mobile or ""))
    params: dict[str, str] = {
        "centre_id": centre_id,
        "first_name": fn,
        "last_name": ln,
        "mobile_digits": mobile_digits,
    }
    exclude_sql = ""
    if exclude_sangat_id:
        exclude_sql = "AND m.id != :exclude_id"
        params["exclude_id"] = exclude_sangat_id

    phone_sql = _normalise_phone_sql("m.mobile")
    row = db.execute(
        text(
            "SELECT m.id FROM sangat m "
            "WHERE m.centre_id = :centre_id "
            "AND m.deleted_at IS NULL "
            "AND LOWER(TRIM(COALESCE(m.first_name, ''))) = :first_name "
            "AND LOWER(TRIM(COALESCE(m.last_name, ''))) = :last_name "
            f"AND {phone_sql} = :mobile_digits "
            f"{exclude_sql} "
            "LIMIT 1"
        ),
        params,
    ).first()
    return str(row[0]) if row else None
