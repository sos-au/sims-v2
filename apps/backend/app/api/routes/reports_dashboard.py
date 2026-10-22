"""Custom Reports & Dashboard endpoints.

Saved queries and dashboards are global (shared across all admins). The query
runner executes raw SELECT statements against the application database with
strict safety guards (SELECT-only, read-only session, 5 000-row cap, 10 s
timeout). Requires the ``reports.dashboard.write`` permission for mutations and
the query runner; ``reports.dashboard.read`` for list / detail views.
"""

from __future__ import annotations

import re
import textwrap

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlmodel import Session, select

from app.api.deps import CurrentUser, SessionDep, require_permission
from app.core.config import settings
from app.core.sqlite import is_sqlite_url
from app.core.time import utc_now
from app.models.base import new_uuid
from app.models.reports_dashboard import (
    Dashboard,
    DashboardCard,
    DashboardCardCreate,
    DashboardCardRead,
    DashboardCardUpdate,
    DashboardCreate,
    DashboardRead,
    DashboardTab,
    DashboardTabCreate,
    DashboardTabRead,
    DashboardTabUpdate,
    DashboardUpdate,
    DashboardWithCards,
    QueryRunResult,
    QueryUsageRead,
    SavedQuery,
    SavedQueryCreate,
    SavedQueryRead,
    SavedQueryUpdate,
    SchemaTableRead,
)

router = APIRouter(prefix="/reports/dashboard", tags=["reports-dashboard"])

_READ_PERM = "reports.dashboard.read"
_WRITE_PERM = "reports.dashboard.write"

_SELECT_RE = re.compile(r"^\s*(--[^\n]*\n\s*|/\*.*?\*/\s*)*SELECT\b", re.IGNORECASE | re.DOTALL)
_ROW_CAP = 5_000
_TIMEOUT_S = 10


# ---------------------------------------------------------------------------
# Query runner helpers
# ---------------------------------------------------------------------------


def _make_readonly_engine():
    db_url = settings.DB_URL
    if is_sqlite_url(db_url):
        # Strip existing ?... parameters and force read-only URI mode.
        base = db_url.split("?")[0]
        ro_url = base + "?mode=ro&uri=true"
        # SQLite URI mode needs the sqlite:/// path adjusted slightly.
        if ro_url.startswith("sqlite:///"):
            file_path = base.removeprefix("sqlite:///")
            ro_url = f"sqlite:///file:{file_path}?mode=ro&uri=true"
        return create_engine(ro_url, connect_args={"check_same_thread": False})
    return create_engine(db_url, connect_args={"read_default_group": "readonly"})


def _run_query(sql: str) -> QueryRunResult:
    if not _SELECT_RE.match(sql):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only SELECT statements are allowed.",
        )
    try:
        engine = _make_readonly_engine()
        with engine.connect() as conn:
            if not is_sqlite_url(settings.DB_URL):
                conn.execute(text(f"SET SESSION MAX_EXECUTION_TIME={_TIMEOUT_S * 1000}"))
            result = conn.execute(text(textwrap.dedent(sql)))
            columns = list(result.keys())
            raw_rows = result.fetchmany(_ROW_CAP + 1)
            truncated = len(raw_rows) > _ROW_CAP
            rows = [list(r) for r in raw_rows[:_ROW_CAP]]
    except OperationalError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Query error: {exc.orig}",
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Query error: {exc}",
        ) from exc
    return QueryRunResult(
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
    )


def _user_label(db: Session, user_id: str | None) -> str | None:
    """Display label (username) for an audit user id, or None."""
    if not user_id:
        return None
    from app.models.user import User

    user = db.get(User, user_id)
    return user.username if user else None


def _used_on(db: Session, query_id: str) -> list[QueryUsageRead]:
    rows = db.exec(
        select(DashboardCard, Dashboard)
        .join(Dashboard, Dashboard.id == DashboardCard.dashboard_id)
        .where(DashboardCard.saved_query_id == query_id)
        .order_by(Dashboard.name)
    ).all()
    return [
        QueryUsageRead(
            dashboard_id=dashboard.id,
            dashboard_name=dashboard.name,
            chart_type=card.chart_type,
        )
        for card, dashboard in rows
    ]


def _query_to_read(db: Session, query: SavedQuery) -> SavedQueryRead:
    return SavedQueryRead(
        id=query.id,
        name=query.name,
        description=query.description,
        sql=query.sql,
        created_by=query.created_by,
        created_by_name=_user_label(db, query.created_by),
        updated_by=query.updated_by,
        updated_by_name=_user_label(db, query.updated_by),
        created_at=query.created_at.isoformat(),
        updated_at=query.updated_at.isoformat(),
        used_on=_used_on(db, query.id),
    )


def _card_to_read(card: DashboardCard, db: Session) -> DashboardCardRead:
    sq = db.get(SavedQuery, card.saved_query_id)
    return DashboardCardRead(
        id=card.id,
        dashboard_id=card.dashboard_id,
        tab_id=card.tab_id,
        saved_query_id=card.saved_query_id,
        position=card.position,
        chart_type=card.chart_type,
        chart_config=card.chart_config,
        saved_query=_query_to_read(db, sq) if sq else None,
    )


def _tabs_for(db: Session, dashboard_id: str) -> list[DashboardTab]:
    return list(
        db.exec(
            select(DashboardTab)
            .where(DashboardTab.dashboard_id == dashboard_id)
            .order_by(DashboardTab.position, DashboardTab.created_at)
        ).all()
    )


def _cards_for_tab(db: Session, tab_id: str) -> list[DashboardCard]:
    return list(
        db.exec(
            select(DashboardCard)
            .where(DashboardCard.tab_id == tab_id)
            .order_by(DashboardCard.position, DashboardCard.created_at)
        ).all()
    )


def _tab_to_read(tab: DashboardTab, db: Session) -> DashboardTabRead:
    return DashboardTabRead(
        id=tab.id,
        dashboard_id=tab.dashboard_id,
        name=tab.name,
        position=tab.position,
        cards=[_card_to_read(c, db) for c in _cards_for_tab(db, tab.id)],
    )


def _renumber_tabs(db: Session, dashboard_id: str) -> None:
    for index, tab in enumerate(_tabs_for(db, dashboard_id)):
        tab.position = index
        db.add(tab)


def _renumber_tab_cards(db: Session, tab_id: str) -> None:
    for index, card in enumerate(_cards_for_tab(db, tab_id)):
        card.position = index
        db.add(card)


def _create_tab(db: Session, dashboard_id: str, name: str, user_id: str) -> DashboardTab:
    now = utc_now()
    tab = DashboardTab(
        id=new_uuid(),
        dashboard_id=dashboard_id,
        name=name.strip()[:120] or "Card",
        position=len(_tabs_for(db, dashboard_id)),
        created_by=user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(tab)
    db.flush()
    return tab


def _prune_empty_tab(db: Session, tab_id: str) -> None:
    """Delete a tab left with no cards (and renumber its dashboard's tabs)."""
    tab = db.get(DashboardTab, tab_id)
    if tab is None:
        return
    if _cards_for_tab(db, tab_id):
        return
    dashboard_id = tab.dashboard_id
    db.delete(tab)
    db.flush()
    _renumber_tabs(db, dashboard_id)


# ---------------------------------------------------------------------------
# Saved Query endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/queries/run",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=QueryRunResult,
)
def run_adhoc_query(body: SavedQueryCreate, db: SessionDep):
    return _run_query(body.sql)


@router.get(
    "/queries",
    dependencies=[Depends(require_permission(_READ_PERM))],
    response_model=list[SavedQueryRead],
)
def list_saved_queries(db: SessionDep):
    queries = db.exec(select(SavedQuery).order_by(SavedQuery.name)).all()
    return [_query_to_read(db, q) for q in queries]


@router.post(
    "/queries",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=SavedQueryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_saved_query(body: SavedQueryCreate, db: SessionDep, current_user: CurrentUser):
    now = utc_now()
    query = SavedQuery(
        id=new_uuid(),
        name=body.name,
        description=body.description,
        sql=body.sql,
        created_by=current_user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(query)
    db.commit()
    db.refresh(query)
    return _query_to_read(db, query)


@router.get(
    "/queries/{query_id}",
    dependencies=[Depends(require_permission(_READ_PERM))],
    response_model=SavedQueryRead,
)
def get_saved_query(query_id: str, db: SessionDep):
    query = db.get(SavedQuery, query_id)
    if not query:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query not found.")
    return _query_to_read(db, query)


@router.put(
    "/queries/{query_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=SavedQueryRead,
)
def update_saved_query(
    query_id: str, body: SavedQueryUpdate, db: SessionDep, current_user: CurrentUser
):
    query = db.get(SavedQuery, query_id)
    if not query:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query not found.")
    if body.name is not None:
        query.name = body.name
    if body.description is not None:
        query.description = body.description
    if body.sql is not None:
        query.sql = body.sql
    query.updated_at = utc_now()
    query.updated_by = current_user.id
    db.commit()
    db.refresh(query)
    return _query_to_read(db, query)


@router.delete(
    "/queries/{query_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_saved_query(query_id: str, db: SessionDep):
    query = db.get(SavedQuery, query_id)
    if not query:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query not found.")
    # Removing a query removes its dashboard cards (and any tab left empty)
    # in the same transaction.
    affected_tabs: set[str] = set()
    for card in db.exec(
        select(DashboardCard).where(DashboardCard.saved_query_id == query_id)
    ).all():
        affected_tabs.add(card.tab_id)
        db.delete(card)
    db.flush()
    for tab_id in affected_tabs:
        _prune_empty_tab(db, tab_id)
    db.delete(query)
    db.commit()


@router.post(
    "/queries/{query_id}/run",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=QueryRunResult,
)
def run_saved_query(query_id: str, db: SessionDep):
    query = db.get(SavedQuery, query_id)
    if not query:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query not found.")
    return _run_query(query.sql)


@router.get(
    "/schema",
    dependencies=[Depends(require_permission(_READ_PERM))],
    response_model=list[SchemaTableRead],
)
def list_queryable_schema(db: SessionDep):
    """Read-only table reference for the query editor (name + columns)."""
    inspector = inspect(db.get_bind())
    tables: list[SchemaTableRead] = []
    for name in sorted(inspector.get_table_names()):
        if name == "alembic_version" or name.startswith("sqlite_"):
            continue
        columns = [c["name"] for c in inspector.get_columns(name)]
        tables.append(SchemaTableRead(name=name, columns=columns))
    return tables


# ---------------------------------------------------------------------------
# Dashboard endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/dashboards",
    dependencies=[Depends(require_permission(_READ_PERM))],
    response_model=list[DashboardRead],
)
def list_dashboards(db: SessionDep):
    dashboards = db.exec(select(Dashboard).order_by(Dashboard.name)).all()
    result: list[DashboardRead] = []
    for d in dashboards:
        names = db.exec(
            select(SavedQuery.name)
            .join(DashboardCard, DashboardCard.saved_query_id == SavedQuery.id)
            .where(DashboardCard.dashboard_id == d.id)
            .order_by(DashboardCard.position)
        ).all()
        result.append(
            DashboardRead(
                id=d.id,
                name=d.name,
                description=d.description,
                created_by=d.created_by,
                created_by_name=_user_label(db, d.created_by),
                created_at=d.created_at.isoformat(),
                card_count=len(names),
                card_names=list(names),
            )
        )
    return result


@router.post(
    "/dashboards",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardRead,
    status_code=status.HTTP_201_CREATED,
)
def create_dashboard(body: DashboardCreate, db: SessionDep, current_user: CurrentUser):
    now = utc_now()
    dashboard = Dashboard(
        id=new_uuid(),
        name=body.name,
        description=body.description,
        created_by=current_user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(dashboard)
    db.commit()
    db.refresh(dashboard)
    return DashboardRead(
        id=dashboard.id,
        name=dashboard.name,
        description=dashboard.description,
        created_by=dashboard.created_by,
        created_by_name=_user_label(db, dashboard.created_by),
        created_at=dashboard.created_at.isoformat(),
    )


@router.get(
    "/dashboards/{dashboard_id}",
    dependencies=[Depends(require_permission(_READ_PERM))],
    response_model=DashboardWithCards,
)
def get_dashboard(dashboard_id: str, db: SessionDep):
    dashboard = db.get(Dashboard, dashboard_id)
    if not dashboard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found.")
    tabs = [_tab_to_read(t, db) for t in _tabs_for(db, dashboard_id)]
    flat_cards = [card for tab in tabs for card in tab.cards]
    return DashboardWithCards(
        id=dashboard.id,
        name=dashboard.name,
        description=dashboard.description,
        created_by=dashboard.created_by,
        created_by_name=_user_label(db, dashboard.created_by),
        created_at=dashboard.created_at.isoformat(),
        cards=flat_cards,
        tabs=tabs,
    )


@router.put(
    "/dashboards/{dashboard_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardRead,
)
def update_dashboard(
    dashboard_id: str, body: DashboardUpdate, db: SessionDep, current_user: CurrentUser
):
    dashboard = db.get(Dashboard, dashboard_id)
    if not dashboard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found.")
    if body.name is not None:
        dashboard.name = body.name
    if body.description is not None:
        dashboard.description = body.description
    dashboard.updated_at = utc_now()
    dashboard.updated_by = current_user.id
    db.commit()
    db.refresh(dashboard)
    return DashboardRead(
        id=dashboard.id,
        name=dashboard.name,
        description=dashboard.description,
        created_by=dashboard.created_by,
        created_by_name=_user_label(db, dashboard.created_by),
        created_at=dashboard.created_at.isoformat(),
    )


@router.delete(
    "/dashboards/{dashboard_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_dashboard(dashboard_id: str, db: SessionDep):
    dashboard = db.get(Dashboard, dashboard_id)
    if not dashboard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found.")
    for card in db.exec(
        select(DashboardCard).where(DashboardCard.dashboard_id == dashboard_id)
    ).all():
        db.delete(card)
    for tab in _tabs_for(db, dashboard_id):
        db.delete(tab)
    db.delete(dashboard)
    db.commit()


# ---------------------------------------------------------------------------
# Dashboard tab endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/dashboards/{dashboard_id}/tabs",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardTabRead,
    status_code=status.HTTP_201_CREATED,
)
def create_tab(
    dashboard_id: str, body: DashboardTabCreate, db: SessionDep, current_user: CurrentUser
):
    if not db.get(Dashboard, dashboard_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found.")
    tab = _create_tab(db, dashboard_id, body.name, current_user.id)
    db.commit()
    db.refresh(tab)
    return _tab_to_read(tab, db)


@router.patch(
    "/dashboards/{dashboard_id}/tabs/{tab_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardTabRead,
)
def update_tab(
    dashboard_id: str,
    tab_id: str,
    body: DashboardTabUpdate,
    db: SessionDep,
    current_user: CurrentUser,
):
    tab = db.get(DashboardTab, tab_id)
    if not tab or tab.dashboard_id != dashboard_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found.")
    if body.name is not None:
        tab.name = body.name.strip()[:120] or tab.name
    if body.position is not None:
        tabs = _tabs_for(db, dashboard_id)
        tabs.remove(tab)
        tabs.insert(max(0, min(body.position, len(tabs))), tab)
        for index, t in enumerate(tabs):
            t.position = index
            db.add(t)
    tab.updated_at = utc_now()
    tab.updated_by = current_user.id
    db.add(tab)
    db.commit()
    db.refresh(tab)
    return _tab_to_read(tab, db)


@router.delete(
    "/dashboards/{dashboard_id}/tabs/{tab_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_tab(dashboard_id: str, tab_id: str, db: SessionDep):
    tab = db.get(DashboardTab, tab_id)
    if not tab or tab.dashboard_id != dashboard_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found.")
    for card in _cards_for_tab(db, tab_id):
        db.delete(card)
    db.delete(tab)
    db.flush()
    _renumber_tabs(db, dashboard_id)
    db.commit()


# ---------------------------------------------------------------------------
# Dashboard card endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/dashboards/{dashboard_id}/cards",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardCardRead,
    status_code=status.HTTP_201_CREATED,
)
def add_card(
    dashboard_id: str, body: DashboardCardCreate, db: SessionDep, current_user: CurrentUser
):
    dashboard = db.get(Dashboard, dashboard_id)
    if not dashboard:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found.")
    saved_query = db.get(SavedQuery, body.saved_query_id)
    if not saved_query:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved query not found.")
    if body.tab_id and body.tab_id != "new":
        tab = db.get(DashboardTab, body.tab_id)
        if not tab or tab.dashboard_id != dashboard_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found.")
    else:
        tab = _create_tab(db, dashboard_id, body.tab_name or saved_query.name, current_user.id)
    now = utc_now()
    siblings = _cards_for_tab(db, tab.id)
    position = body.position if body.position is not None else len(siblings)
    card = DashboardCard(
        id=new_uuid(),
        dashboard_id=dashboard_id,
        tab_id=tab.id,
        saved_query_id=body.saved_query_id,
        position=position,
        chart_type=body.chart_type,
        chart_config=body.chart_config,
        created_by=current_user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(card)
    db.flush()
    if body.position is not None:
        siblings = [c for c in _cards_for_tab(db, tab.id) if c.id != card.id]
        siblings.insert(max(0, min(body.position, len(siblings))), card)
        for index, c in enumerate(siblings):
            c.position = index
            db.add(c)
    else:
        _renumber_tab_cards(db, tab.id)
    db.commit()
    db.refresh(card)
    return _card_to_read(card, db)


@router.put(
    "/dashboards/{dashboard_id}/cards/{card_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    response_model=DashboardCardRead,
)
def update_card(
    dashboard_id: str,
    card_id: str,
    body: DashboardCardUpdate,
    db: SessionDep,
    current_user: CurrentUser,
):
    card = db.get(DashboardCard, card_id)
    if not card or card.dashboard_id != dashboard_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found.")
    old_tab_id = card.tab_id
    if body.tab_id is not None and body.tab_id != card.tab_id:
        if body.tab_id == "new":
            saved_query = db.get(SavedQuery, card.saved_query_id)
            tab = _create_tab(
                db, dashboard_id, saved_query.name if saved_query else "Card", current_user.id
            )
        else:
            tab = db.get(DashboardTab, body.tab_id)
            if not tab or tab.dashboard_id != dashboard_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tab not found.")
        card.tab_id = tab.id
        card.position = len(_cards_for_tab(db, tab.id))
    if body.chart_type is not None:
        card.chart_type = body.chart_type
    if body.chart_config is not None:
        card.chart_config = body.chart_config
    card.updated_at = utc_now()
    card.updated_by = current_user.id
    db.add(card)
    db.flush()
    if body.position is not None:
        siblings = [c for c in _cards_for_tab(db, card.tab_id) if c.id != card.id]
        siblings.insert(max(0, min(body.position, len(siblings))), card)
        for index, c in enumerate(siblings):
            c.position = index
            db.add(c)
    else:
        _renumber_tab_cards(db, card.tab_id)
    if card.tab_id != old_tab_id:
        _prune_empty_tab(db, old_tab_id)
    db.commit()
    db.refresh(card)
    return _card_to_read(card, db)


@router.delete(
    "/dashboards/{dashboard_id}/cards/{card_id}",
    dependencies=[Depends(require_permission(_WRITE_PERM))],
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_card(dashboard_id: str, card_id: str, db: SessionDep):
    card = db.get(DashboardCard, card_id)
    if not card or card.dashboard_id != dashboard_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Card not found.")
    tab_id = card.tab_id
    db.delete(card)
    db.flush()
    _renumber_tab_cards(db, tab_id)
    _prune_empty_tab(db, tab_id)
    db.commit()
