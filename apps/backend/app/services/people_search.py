"""Shared name + phone search semantics for the people list endpoints.

Used identically by the sevadars, sangat and waitlist list endpoints
so a search box behaves the same everywhere. The semantics are:

* The query is split on whitespace into tokens; **every** token must match (AND).
* A token containing a digit is a *phone token*: non-digits are stripped from it
  and it is matched as a substring of the stored phone number compared
  digits-only (the stored value may contain spaces / dashes / parens / ``+``, so
  the column is normalised the same way before the LIKE).
* A non-phone token matches ``first_name LIKE %token%`` OR ``last_name LIKE %token%``.

Both list-query styles in this codebase are supported:

* :func:`build_search_clauses` returns ``(sql_fragments, params)`` for the
   raw-SQL endpoints (e.g. ``sangat.py``), referencing a sangat alias.
* :func:`apply_search` appends the equivalent predicates to a SQLModel/SQLAlchemy
   ``select`` statement that has ``sangat`` joined, via ``text()`` so paths
  stay byte-for-byte consistent.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import text


def _digits(s: str) -> str:
    """Strip every non-digit character from ``s``."""
    return "".join(ch for ch in s if ch.isdigit())


def _has_digit(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


def _normalise_phone_sql(col: str) -> str:
    """SQL that strips spaces, dashes, parens and ``+`` from a phone column so it
    can be compared digits-only against a normalised search token."""
    return (
        f"REPLACE(REPLACE(REPLACE(REPLACE(REPLACE({col}, ' ', ''), "
        f"'-', ''), '(', ''), ')', ''), '+', '')"
    )


def build_search_clauses(
    search: Optional[str],
    *,
    alias: str,
    phone_cols: Optional[list[str]] = None,
    prefix: str = "sw",
    numeric_id_col: Optional[str] = None,
) -> tuple[list[str], dict]:
    """Build AND-ed SQL search predicates for the raw-SQL list endpoints.

    Parameters
    ----------
    search:
        The raw search box value (may be ``None`` / blank → no predicates).
    alias:
        The sangat table alias used in the surrounding query (e.g. ``"m"``).
    phone_cols:
        Phone columns (already qualified-able by ``alias``) to match a phone
        token against, e.g. ``["mobile", "alt_phone"]``. Defaults to
        ``["mobile"]``.
    prefix:
        Bind-parameter name prefix, kept unique per call site.
    numeric_id_col:
        An extra fully-qualified numeric column (e.g.
        ``"sevadar.legacy_sevadar_id"``) to OR into a digit token's match —
        lets a search box double as an id lookup. Omit for callers with no
         such column (sangat, waitlist).

    Returns ``(fragments, params)`` — each fragment is a parenthesised boolean
    expression to be joined with ``AND``; ``params`` holds the bound values.
    """
    phone_cols = phone_cols or ["mobile"]
    fragments: list[str] = []
    params: dict = {}
    if not search:
        return fragments, params
    if len(search) > 100:
        raise ValueError("search must be 100 characters or fewer")

    for i, token in enumerate(search.split()):
        key = f"{prefix}{i}"
        if _has_digit(token):
            digits = _digits(token)
            if not digits:
                continue
            params[key] = f"%{digits}%"
            ors = " OR ".join(
                f"{_normalise_phone_sql(f'{alias}.{col}')} LIKE :{key}" for col in phone_cols
            )
            if numeric_id_col:
                ors += f" OR CAST({numeric_id_col} AS CHAR) LIKE :{key}"
            fragments.append(f"({ors})")
        else:
            params[key] = f"%{token}%"
            fragments.append(f"({alias}.first_name LIKE :{key} OR {alias}.last_name LIKE :{key})")
    return fragments, params


def apply_search(
    stmt,
    search: Optional[str],
    *,
    phone_cols: Optional[list[str]] = None,
    numeric_id_col: Optional[str] = None,
):
    """Append the name+phone search predicates to a SQLModel ``select`` stmt.

    The statement must already join the ``sangat`` table (SQLAlchemy emits its
    ``__tablename__`` — ``sangat`` — into the SQL, which ``text()`` fragments
    reference). Phone columns are matched on ``sangat`` unless qualified. See
    :func:`build_search_clauses` for ``numeric_id_col``.
    """
    fragments, params = build_search_clauses(
        search, alias="sangat", phone_cols=phone_cols, numeric_id_col=numeric_id_col
    )
    for frag in fragments:
        stmt = stmt.where(text(frag))
    if params:
        stmt = stmt.params(**params)
    return stmt
