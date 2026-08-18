"""Sangat identity helpers — duplicate detection for create/update."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import text
from sqlmodel import Session

from app.services.people_search import _digits, _normalise_phone_sql


@dataclass(frozen=True)
class DuplicateCandidate:
    """Explainable, non-binding identity match returned for operator review."""

    candidate_id: str
    first_name: str | None
    last_name: str | None
    mobile: str | None
    email: str | None
    score: float
    reasons: tuple[str, ...]


def _normalise_text(value: str | None) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def find_duplicate_candidates(
    db: Session,
    *,
    centre_id: str,
    first_name: str | None,
    last_name: str | None,
    mobile: str | None,
    email: str | None = None,
    exclude_sangat_id: str | None = None,
    limit: int = 200,
) -> list[DuplicateCandidate]:
    """Return bounded, explainable candidates without attaching any identity."""
    if limit < 1 or limit > 500:
        raise ValueError("duplicate candidate limit must be between 1 and 500")
    params: dict[str, object] = {"centre_id": centre_id, "limit": limit}
    exclude_sql = ""
    if exclude_sangat_id:
        exclude_sql = "AND m.id != :exclude_id"
        params["exclude_id"] = exclude_sangat_id
    rows = db.execute(
        text(
            "SELECT m.id, m.first_name, m.last_name, m.mobile, m.email "
            "FROM sangat m WHERE m.centre_id = :centre_id "
            "AND m.deleted_at IS NULL AND m.status != 'DECEASED' "
            f"{exclude_sql} ORDER BY m.id LIMIT :limit"
        ),
        params,
    ).all()

    wanted_name = " ".join(
        part for part in (_normalise_text(first_name), _normalise_text(last_name)) if part
    )
    wanted_mobile = _digits(str(mobile or ""))
    wanted_email = _normalise_text(email)
    candidates: list[DuplicateCandidate] = []
    for row in rows:
        candidate_name = " ".join(
            part
            for part in (_normalise_text(row.first_name), _normalise_text(row.last_name))
            if part
        )
        candidate_mobile = _digits(str(row.mobile or ""))
        candidate_email = _normalise_text(row.email)
        reasons: list[str] = []
        score = 0.0
        if wanted_mobile and wanted_mobile == candidate_mobile:
            score += 0.55
            reasons.append("mobile matches after normalisation")
        if wanted_email and wanted_email == candidate_email:
            score += 0.55
            reasons.append("email matches after normalisation")
        if wanted_name and wanted_name == candidate_name:
            score += 0.35
            reasons.append("full name matches after normalisation")
        elif wanted_name and candidate_name:
            similarity = SequenceMatcher(None, wanted_name, candidate_name).ratio()
            if similarity >= 0.88:
                score += 0.2
                reasons.append("name is highly similar")
        if score < 0.35:
            continue
        candidates.append(
            DuplicateCandidate(
                candidate_id=str(row.id),
                first_name=row.first_name,
                last_name=row.last_name,
                mobile=row.mobile,
                email=row.email,
                score=min(round(score, 2), 1.0),
                reasons=tuple(reasons),
            )
        )
    candidates.sort(key=lambda item: (-item.score, item.candidate_id))
    return candidates


def duplicate_candidate_payload(candidate: DuplicateCandidate) -> dict[str, object]:
    return {
        "candidate_id": candidate.candidate_id,
        "first_name": candidate.first_name,
        "last_name": candidate.last_name,
        "mobile": candidate.mobile,
        "email": candidate.email,
        "score": candidate.score,
        "reasons": list(candidate.reasons),
    }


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
