"""Deterministic duplicate matching for Sangat and Sevadar entry flows."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

_DEFAULT_LIMIT = 200
_MAX_LIMIT = 500


def normalise_match_value(value: object, kind: str) -> str:
    """Return a stable comparison value without changing the stored value."""
    raw = unicodedata.normalize("NFKD", str(value or ""))
    raw = "".join(char for char in raw if not unicodedata.combining(char))
    if kind == "mobile":
        digits = re.sub(r"\D", "", raw)
        if digits.startswith("61") and len(digits) == 11:
            digits = "0" + digits[2:]
        return digits
    if kind == "email":
        return " ".join(raw.strip().casefold().split())
    cleaned = re.sub(r"[^\w]+", " ", raw, flags=re.UNICODE)
    tokens = cleaned.casefold().split()
    if kind == "name":
        return " ".join(sorted(tokens))
    return " ".join(tokens)


def _soundex(value: str) -> str:
    """Small ASCII Soundex implementation used for deterministic name matching."""
    letters = re.sub(r"[^a-z]", "", value.casefold())
    if not letters:
        return ""
    groups = {**dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2")}
    groups.update(dict.fromkeys("dt", "3"), **dict.fromkeys("l", "4"))
    groups.update(dict.fromkeys("mn", "5"), **dict.fromkeys("r", "6"))
    result = letters[0].upper()
    previous = groups.get(letters[0], "")
    for char in letters[1:]:
        code = groups.get(char, "")
        if code and code != previous:
            result += code
        previous = code

    return (result + "000")[:4]


def _metaphone(value: str) -> str:
    letters = re.sub(r"[^a-z]", "", value.casefold())
    if not letters:
        return ""
    letters = re.sub(r"^kn", "n", letters)
    letters = re.sub(r"^ph", "f", letters)
    letters = letters.replace("ph", "f").replace("ght", "t")
    letters = letters.translate(str.maketrans({"c": "k", "q": "k", "x": "ks"}))
    first = letters[0]
    tail = re.sub(r"[aeiouy]", "", letters[1:])
    return first + re.sub(r"(.)\1+", r"\1", tail)


def _double_metaphone(value: str) -> tuple[str, str]:
    primary = _metaphone(value)
    alternate = primary.replace("k", "c", 1) if "k" in primary else primary
    return primary, alternate


def _phonetic_match(left: str, right: str) -> bool:
    methods = (
        (_soundex(left), _soundex(right)),
        (_metaphone(left), _metaphone(right)),
        (_double_metaphone(left), _double_metaphone(right)),
    )
    return any(first and first == second for first, second in methods)


def _name_similarity(submitted: str, candidate: str) -> tuple[int, str] | None:
    if not submitted or not candidate:
        return None
    if submitted == candidate:
        return 45, "name_exact"
    submitted_tokens = submitted.split()
    candidate_tokens = candidate.split()
    if len(submitted_tokens) == len(candidate_tokens) and all(
        _phonetic_match(left, right) for left, right in zip(submitted_tokens, candidate_tokens)
    ):
        return 40, "name_phonetic"
    ratio = SequenceMatcher(None, submitted, candidate).ratio()
    if ratio >= 0.84:
        return 30, "name_similar"
    return None


@dataclass(frozen=True)
class DuplicateScore:
    score: int
    reasons: tuple[str, ...]
    has_name_match: bool = False
    has_contact_match: bool = False

    @property
    def is_high(self) -> bool:
        """High means a name and at least one direct contact agree."""
        return self.has_name_match and self.has_contact_match and self.score >= 80


@dataclass(frozen=True)
class DuplicateCandidate:
    """Explainable, non-binding identity match returned for operator review."""

    candidate_id: str
    first_name: str | None
    last_name: str | None
    mobile: str | None
    email: str | None
    score: int
    reasons: tuple[str, ...]
    centre_id: str | None = None
    centre_name: str | None = None
    suburb: str | None = None
    emergency_contacts: tuple[dict[str, Any], ...] = ()
    status: str | None = None


def _as_dict(value: object | None) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value is None:
        return {}
    return {key: getattr(value, key) for key in dir(value) if not key.startswith("_")}


def _person_name(person: dict[str, Any]) -> str:
    name = person.get("name")
    if name:
        return normalise_match_value(name, "name")
    return normalise_match_value(
        " ".join(str(person.get(key) or "") for key in ("first_name", "last_name")), "name"
    )


def _contact_values(person: dict[str, Any]) -> tuple[str, str]:
    return (
        normalise_match_value(person.get("mobile"), "mobile"),
        normalise_match_value(person.get("email"), "email"),
    )


def normalise_emergency_contact_key(contact: dict[str, Any]) -> str:
    """Return the shared key used to merge and decide emergency contacts."""
    return "|".join(
        (
            normalise_match_value(contact.get("name"), "name"),
            normalise_match_value(contact.get("phone"), "mobile"),
        )
    )


def emergency_contact_decision(decisions: object, contact: dict[str, Any]) -> str:
    """Resolve a contact decision from the explicit raw-contact review payload."""
    if not isinstance(decisions, list):
        return "LEAVE_UNCHANGED"
    contact_key = normalise_emergency_contact_key(contact)
    matched_decisions: list[str] = []
    for item in decisions:
        if not isinstance(item, dict):
            continue
        reviewed_contact = item.get("contact")
        decision = item.get("decision")
        if (
            isinstance(reviewed_contact, dict)
            and normalise_emergency_contact_key(reviewed_contact) == contact_key
            and isinstance(decision, str)
            and decision in {"KEEP_EXISTING", "USE_SUBMITTED", "LEAVE_UNCHANGED"}
        ):
            matched_decisions.append(decision)
    if "USE_SUBMITTED" in matched_decisions:
        return "USE_SUBMITTED"
    if "KEEP_EXISTING" in matched_decisions:
        return "KEEP_EXISTING"
    return "LEAVE_UNCHANGED"


def _emergency_matches(submitted: dict[str, Any], candidate: dict[str, Any]) -> bool:
    submitted_contacts = (
        submitted.get("emergency_contacts") or submitted.get("emergency_contact") or []
    )
    candidate_contacts = (
        candidate.get("emergency_contacts") or candidate.get("emergency_contact") or []
    )
    for left in submitted_contacts:
        left_dict = _as_dict(left)
        for right in candidate_contacts:
            right_dict = _as_dict(right)
            if normalise_match_value(left_dict.get("phone"), "mobile") and normalise_match_value(
                left_dict.get("phone"), "mobile"
            ) == normalise_match_value(right_dict.get("phone"), "mobile"):
                return True
            if normalise_match_value(left_dict.get("name"), "name") and normalise_match_value(
                left_dict.get("name"), "name"
            ) == normalise_match_value(right_dict.get("name"), "name"):
                return True
    return False


def score_candidate(submitted: dict[str, Any], candidate: dict[str, Any]) -> DuplicateScore:
    """Score identity signals on an integer 0–100 scale; never a probability."""
    submitted = _as_dict(submitted)
    candidate = _as_dict(candidate)
    score = 0
    reasons: list[str] = []
    name_match = _name_similarity(_person_name(submitted), _person_name(candidate))
    if name_match:
        score += name_match[0]
        reasons.append(name_match[1])
    submitted_mobile, submitted_email = _contact_values(submitted)
    candidate_mobile, candidate_email = _contact_values(candidate)
    contact_match = False
    if submitted_mobile and submitted_mobile == candidate_mobile:
        score += 45
        reasons.append("mobile_exact")
        contact_match = True
    if submitted_email and submitted_email == candidate_email:
        score += 45
        reasons.append("email_exact")
        contact_match = True
    submitted_suburb = normalise_match_value(submitted.get("suburb"), "suburb")
    candidate_suburb = normalise_match_value(candidate.get("suburb"), "suburb")
    if submitted_suburb and submitted_suburb == candidate_suburb:
        score += 10
        reasons.append("suburb_exact")
    if _emergency_matches(submitted, candidate):
        score += 15
        reasons.append("emergency_contact_exact")
    return DuplicateScore(
        score=min(score, 100),
        reasons=tuple(reasons),
        has_name_match=name_match is not None,
        has_contact_match=contact_match,
    )


def _submitted_from_args(
    submitted: dict[str, Any] | None,
    *,
    centre_id: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    mobile: str | None = None,
    email: str | None = None,
    suburb: str | None = None,
    emergency_contacts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if submitted is not None:
        return dict(submitted)
    return {
        "centre_id": centre_id,
        "first_name": first_name,
        "last_name": last_name,
        "mobile": mobile,
        "email": email,
        "suburb": suburb,
        "emergency_contacts": emergency_contacts or [],
    }


def find_duplicate_candidates(
    db: Session,
    submitted: dict[str, Any] | None = None,
    *,
    centre_id: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    mobile: str | None = None,
    email: str | None = None,
    suburb: str | None = None,
    emergency_contacts: list[dict[str, Any]] | None = None,
    exclude_sangat_id: str | None = None,
    limit: int = _DEFAULT_LIMIT,
) -> list[DuplicateCandidate]:
    """Search every non-deleted person, then apply the result bound."""
    if not 1 <= limit <= _MAX_LIMIT:
        raise ValueError("duplicate candidate limit must be between 1 and 500")
    wanted = _submitted_from_args(
        submitted,
        centre_id=centre_id,
        first_name=first_name,
        last_name=last_name,
        mobile=mobile,
        email=email,
        suburb=suburb,
        emergency_contacts=emergency_contacts,
    )
    if not any(
        (
            _person_name(wanted),
            *_contact_values(wanted),
            normalise_match_value(wanted.get("suburb"), "suburb"),
            wanted.get("emergency_contacts"),
        )
    ):
        return []
    candidates: list[DuplicateCandidate] = []
    after_id: str | None = None
    scan_page_size = 500
    while True:
        params: dict[str, Any] = {"scan_limit": scan_page_size}
        cursor_sql = ""
        if after_id is not None:
            params["after_id"] = after_id
            cursor_sql = "AND m.id > :after_id "
        if exclude_sangat_id:
            params["exclude_id"] = exclude_sangat_id
            exclude_sql = "AND m.id != :exclude_id "
        else:
            exclude_sql = ""
        rows = db.execute(
            text(
                "SELECT m.id, m.first_name, m.last_name, m.mobile, m.status, m.centre_id, "
                "sd.email, c.name, f.suburb FROM sangat m "
                "LEFT JOIN sevadar sd ON sd.sangat_id = m.id "
                "LEFT JOIN centre c ON c.id = m.centre_id "
                "LEFT JOIN family_sangat fs ON fs.sangat_id = m.id "
                "LEFT JOIN family f ON f.id = fs.family_id "
                "WHERE 1 = 1 "
                f"{exclude_sql}{cursor_sql}"
                "ORDER BY m.id LIMIT :scan_limit"
            ),
            params,
        ).all()
        if not rows:
            break
        for row in rows:
            contacts = (
                db.execute(
                    text(
                        "SELECT ec.name, ec.phone, ec.relationship, ec.is_primary, ec.notes "
                        "FROM emergency_contact ec JOIN sevadar sd2 ON sd2.id = ec.sevadar_id "
                        "WHERE sd2.sangat_id = :sid "
                        "ORDER BY ec.is_primary DESC, ec.name"
                    ),
                    {"sid": row.id},
                )
                .mappings()
                .all()
            )
            candidate_dict = {
                "first_name": row.first_name,
                "last_name": row.last_name,
                "mobile": row.mobile,
                "email": row.email,
                "suburb": row.suburb,
                "emergency_contacts": [dict(contact) for contact in contacts],
            }
            result = score_candidate(wanted, candidate_dict)
            if result.score < 20:
                continue
            candidates.append(
                DuplicateCandidate(
                    candidate_id=str(row.id),
                    first_name=row.first_name,
                    last_name=row.last_name,
                    mobile=row.mobile,
                    email=row.email,
                    score=result.score,
                    reasons=result.reasons,
                    centre_id=row.centre_id,
                    centre_name=row.name,
                    suburb=row.suburb,
                    emergency_contacts=tuple(dict(contact) for contact in contacts),
                    status=row.status,
                )
            )
            candidates.sort(key=lambda item: (-item.score, item.candidate_id))
            if len(candidates) > limit:
                candidates.pop()
        after_id = str(rows[-1].id)
        if len(rows) < scan_page_size:
            break
    return candidates


def duplicate_candidate_payload(
    candidate: DuplicateCandidate,
    *,
    redact_personal: bool = False,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "candidate_id": candidate.candidate_id,
        "first_name": candidate.first_name,
        "last_name": candidate.last_name,
        "mobile": candidate.mobile,
        "email": candidate.email,
        "score": candidate.score,
        "reasons": list(candidate.reasons),
        "centre_id": candidate.centre_id,
        "centre_name": candidate.centre_name,
        "suburb": candidate.suburb,
        "emergency_contacts": list(candidate.emergency_contacts),
        "status": candidate.status,
    }
    if redact_personal:
        for key in ("first_name", "last_name", "mobile", "email", "suburb"):
            payload[key] = None
        payload["emergency_contacts"] = []
    return payload


def find_duplicate_sangat_id(
    db: Session,
    *,
    centre_id: str,
    first_name: str | None,
    last_name: str | None,
    mobile: str | None,
    exclude_sangat_id: str | None = None,
) -> str | None:
    """Return an exact active Sangat id for legacy callers."""
    result = find_duplicate_candidates(
        db,
        {
            "first_name": first_name,
            "last_name": last_name,
            "mobile": mobile,
        },
        exclude_sangat_id=exclude_sangat_id,
        limit=500,
    )
    wanted_name = _person_name({"first_name": first_name, "last_name": last_name})
    wanted_mobile = normalise_match_value(mobile, "mobile")
    for candidate in result:
        if (
            candidate.centre_id == centre_id
            and _person_name({"first_name": candidate.first_name, "last_name": candidate.last_name})
            == wanted_name
            and normalise_match_value(candidate.mobile, "mobile") == wanted_mobile
        ):
            return candidate.candidate_id
    return None


def record_duplicate_review(db: Session, review_input: dict[str, Any], actor_id: str):
    """Persist complete operator decisions in the caller's transaction."""
    from app.models.duplicate_review import DuplicateReview

    candidate_ids = [str(value) for value in review_input.get("candidate_ids", [])]
    raw_scores = review_input.get("candidate_scores") or {}
    candidate_scores = {str(key): int(value) for key, value in raw_scores.items()}
    score = int(review_input.get("score", 0))
    action = str(review_input["action"])
    if action not in {"USE_EXISTING", "CREATE_SEPARATE"}:
        raise ValueError("invalid duplicate review action")
    if not 0 <= score <= 100 or any(not 0 <= value <= 100 for value in candidate_scores.values()):
        raise ValueError("duplicate review score must be between 0 and 100")
    review = DuplicateReview(
        centre_id=str(review_input["centre_id"]),
        candidate_ids=candidate_ids,
        candidate_scores=candidate_scores,
        score=score,
        action=action,
        field_decisions=dict(review_input.get("field_decisions") or {}),
        result_sangat_id=review_input.get("result_sangat_id"),
        linked_sangat_id=review_input.get("linked_sangat_id"),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(review)
    db.flush()
    return review


def delete_duplicate_reviews_for_sangat(db: Session, sangat_id: str) -> int:
    """Remove personal review detail before a person graph is permanently deleted."""
    from app.models.duplicate_review import DuplicateReview

    reviews = (
        db.query(DuplicateReview)
        .filter(
            (DuplicateReview.linked_sangat_id == sangat_id)
            | (DuplicateReview.result_sangat_id == sangat_id)
        )
        .all()
    )
    count = len(reviews)
    for review in reviews:
        db.delete(review)
    db.flush()
    return count
