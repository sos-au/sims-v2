"""Family household helpers — Decision 031 family-owned address."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session

from app.models.base import new_uuid
from app.models.centre import AustralianState
from app.services import audit_service
from app.services.people_search import build_search_clauses
from app.services.suburb_validation import validate_suburb


def normalize_suburb(suburb: str | None) -> str:
    value = (suburb or "").strip()
    if not value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="suburb is required when creating a family.",
        )
    return value


def suburb_contains_param(suburb: str | None) -> str | None:
    """Bind value for case-insensitive suburb contains matching, or None to skip."""
    term = (suburb or "").strip().lower()
    if not term:
        return None
    return f"%{term}%"


def suburb_contains_sql(*, family_alias: str = "f", param: str = "suburb") -> str:
    """SQL predicate: family suburb contains ``:param`` (case-insensitive)."""
    return f"LOWER(TRIM({family_alias}.suburb)) LIKE :{param}"


def family_search_where_parts(
    search: str | None,
    *,
    family_alias: str = "f",
    member_alias: str = "m_search",
    prefix: str = "fs",
) -> tuple[list[str], dict]:
    """SQL WHERE fragments for family list/export search.

    A family matches when every token matches its suburb (case-insensitive, AND),
    when one active sangat member matches every token (name + phone semantics
    from :mod:`app.services.people_search`, AND on the same row), or when the
    search looks up the household's own FAM- reference.
    """
    fragments: list[str] = []
    params: dict = {}
    search_term = (search or "").strip()
    if not search_term:
        return fragments, params
    if len(search_term) > 100:
        raise ValueError("search must be 100 characters or fewer")

    tokens = search_term.split()
    suburb_parts: list[str] = []
    for index, token in enumerate(tokens):
        suburb_key = f"{prefix}sub{index}"
        params[suburb_key] = f"%{token.lower()}%"
        suburb_parts.append(f"LOWER(TRIM(COALESCE({family_alias}.suburb, ''))) LIKE :{suburb_key}")
    suburb_clause = " AND ".join(suburb_parts)

    member_frags, member_params = build_search_clauses(
        search_term,
        alias=member_alias,
        phone_cols=["mobile", "alt_phone"],
        prefix=prefix,
    )
    member_clause = " AND ".join(member_frags) if member_frags else "1=0"
    params.update(member_params)

    # The household's own reference lives in external_identifier_alias rather
    # than on the family row, and it is the number printed on a card, so an
    # operator reading one off paper expects it to find the household. Matched
    # on the whole search term: a reference is one token, never several.
    ref_key = f"{prefix}ref"
    params[ref_key] = f"%{search_term.lower()}%"
    reference_clause = (
        "EXISTS (SELECT 1 FROM external_identifier_alias fa_search "
        "WHERE fa_search.entity_type = 'family' "
        f"AND fa_search.entity_uuid = {family_alias}.id "
        # Stored as the enum name, which is how SQLAlchemy persists it.
        "AND fa_search.identifier_type = 'HUMAN_REF' "
        "AND fa_search.valid_to IS NULL "
        f"AND LOWER(fa_search.external_id) LIKE :{ref_key})"
    )

    fragments.append(
        f"(({suburb_clause}) OR {reference_clause} OR EXISTS ("
        "SELECT 1 FROM family_sangat fm_search "
        f"JOIN sangat {member_alias} ON {member_alias}.id = fm_search.sangat_id "
        f"AND {member_alias}.status = 'ACTIVE' "
        f"AND {member_alias}.centre_id = {family_alias}.centre_id "
        f"WHERE fm_search.family_id = {family_alias}.id "
        f"AND {member_clause}"
        "))"
    )

    return fragments, params


def parse_optional_state(state: str | AustralianState | None) -> str | None:
    if state is None or state == "":
        return None
    if isinstance(state, AustralianState):
        return state.value
    try:
        return AustralianState(state).value
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid state: {state}",
        ) from exc


def create_family(
    db: Session,
    *,
    centre_id: str,
    suburb: str,
    actor_id: str,
    state: str | AustralianState | None = None,
    postcode: str | None = None,
    comments: str | None = None,
) -> str:
    """Insert a family row with required suburb. Does not commit."""
    suburb_val = normalize_suburb(suburb)
    state_val = parse_optional_state(state)
    if state_val is None:
        centre_state = db.execute(
            text("SELECT state FROM centre WHERE id = :cid"),
            {"cid": centre_id},
        ).scalar_one_or_none()
        state_val = parse_optional_state(centre_state)
    canonical = validate_suburb(db, suburb=suburb_val, state=state_val)
    suburb_val = canonical.name
    postcode_val = canonical.postcode
    family_id = new_uuid()
    db.execute(
        text(
            "INSERT INTO family "
            "(id, centre_id, suburb, state, postcode, comments, "
            " created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :cid, :suburb, :state, :postcode, :comments, "
            " :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": family_id,
            "cid": centre_id,
            "suburb": suburb_val,
            "state": state_val,
            "postcode": postcode_val,
            "comments": comments,
            "uid": actor_id,
        },
    )
    audit_service.record_registered(
        db,
        action="family.create",
        entity_type="family",
        entity_id=family_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="suburb",
        old_value=None,
        new_value=suburb_val,
    )
    return family_id


def link_sangat_to_family(
    db: Session,
    *,
    sangat_id: str,
    family_id: str,
    actor_id: str,
    centre_id: str,
) -> str | None:
    """Replace current membership with family_id. Returns previous family_id."""
    old = db.execute(
        text("SELECT family_id FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
        {"sid": sangat_id},
    ).first()
    old_family_id = old[0] if old else None
    db.execute(text("DELETE FROM family_sangat WHERE sangat_id = :sid"), {"sid": sangat_id})
    db.execute(
        text(
            "INSERT INTO family_sangat "
            "(id, family_id, sangat_id, created_by, created_at, updated_by, updated_at) "
            "VALUES (:id, :fid, :sid, :uid, CURRENT_TIMESTAMP, :uid, CURRENT_TIMESTAMP)"
        ),
        {
            "id": new_uuid(),
            "fid": family_id,
            "sid": sangat_id,
            "uid": actor_id,
        },
    )
    audit_service.record_registered(
        db,
        action="sangat.family_assign",
        entity_type="sangat",
        entity_id=sangat_id,
        actor_id=actor_id,
        centre_id=centre_id,
        field="family_id",
        old_value=old_family_id,
        new_value=family_id,
    )
    return old_family_id


def require_family_in_centre(
    db: Session, *, family_id: str, centre_id: str, access_centre_check
) -> None:
    fam = db.execute(
        text("SELECT id, centre_id FROM family WHERE id = :fid"), {"fid": family_id}
    ).first()
    if fam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    access_centre_check(fam[1])
    if fam[1] != centre_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Family and sangat person must belong to the same centre.",
        )


def family_suburb_for_sangat(db: Session, sangat_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT f.suburb FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": sangat_id},
    ).first()
    return row[0] if row else None


def family_postcode_for_sangat(db: Session, sangat_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT f.postcode FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": sangat_id},
    ).first()
    return row[0] if row else None


def family_state_for_sangat(db: Session, sangat_id: str) -> str | None:
    row = db.execute(
        text(
            "SELECT f.state FROM family_sangat fm "
            "JOIN family f ON f.id = fm.family_id "
            "WHERE fm.sangat_id = :sid LIMIT 1"
        ),
        {"sid": sangat_id},
    ).first()
    return row[0] if row else None


def set_family_suburb_for_sangat(
    db: Session,
    *,
    sangat_id: str,
    centre_id: str,
    suburb: str,
    actor_id: str,
    state: str | AustralianState | None = None,
) -> None:
    """Update linked family suburb, or mint a family when orphan."""
    suburb_val = normalize_suburb(suburb)
    link = db.execute(
        text("SELECT family_id FROM family_sangat WHERE sangat_id = :sid LIMIT 1"),
        {"sid": sangat_id},
    ).first()
    if link is None:
        family_id = create_family(
            db,
            centre_id=centre_id,
            suburb=suburb_val,
            state=state,
            actor_id=actor_id,
        )
        from app.services.identifiers import allocate_human_reference_for_request

        allocate_human_reference_for_request(
            db,
            entity_type="family",
            entity_uuid=family_id,
            centre_id=centre_id,
            writer_id=f"api:{actor_id}",
            created_by=actor_id,
        )
        link_sangat_to_family(
            db,
            sangat_id=sangat_id,
            family_id=family_id,
            actor_id=actor_id,
            centre_id=centre_id,
        )
        return
    family_id = link[0]
    old = db.execute(
        text("SELECT suburb, state, postcode FROM family WHERE id = :fid"),
        {"fid": family_id},
    ).first()
    if old is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Family household not found.",
        )
    canonical = validate_suburb(db, suburb=suburb_val, state=old[1])
    suburb_val = canonical.name
    postcode_val = canonical.postcode
    db.execute(
        text(
            "UPDATE family SET suburb = :suburb, postcode = :postcode, "
            "updated_by = :uid, updated_at = CURRENT_TIMESTAMP WHERE id = :fid"
        ),
        {
            "suburb": suburb_val,
            "postcode": postcode_val,
            "uid": actor_id,
            "fid": family_id,
        },
    )
    if old[0] != suburb_val:
        audit_service.record_registered(
            db,
            action="family.update",
            entity_type="family",
            entity_id=family_id,
            actor_id=actor_id,
            centre_id=centre_id,
            field="suburb",
            old_value=old[0],
            new_value=suburb_val,
        )
    if old[2] != postcode_val:
        audit_service.record_registered(
            db,
            action="family.update",
            entity_type="family",
            entity_id=family_id,
            actor_id=actor_id,
            centre_id=centre_id,
            field="postcode",
            old_value=old[2],
            new_value=postcode_val,
        )
