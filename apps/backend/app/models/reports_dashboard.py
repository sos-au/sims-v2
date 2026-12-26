"""SavedQuery, Dashboard, DashboardTab, and DashboardCard models (Custom Reports)."""

from typing import Optional

from sqlalchemy import Text
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import AuditBase


class SavedQuery(AuditBase, table=True):
    __tablename__ = "saved_query"

    name: str = Field(max_length=255, nullable=False)
    description: Optional[str] = Field(default=None, sa_type=Text, nullable=True)
    sql: str = Field(sa_type=Text, nullable=False)

    dashboard_cards: list["DashboardCard"] = Relationship(back_populates="saved_query")


class Dashboard(AuditBase, table=True):
    __tablename__ = "dashboard"

    name: str = Field(max_length=255, nullable=False)
    description: Optional[str] = Field(default=None, sa_type=Text, nullable=True)

    cards: list["DashboardCard"] = Relationship(back_populates="dashboard")
    tabs: list["DashboardTab"] = Relationship(back_populates="dashboard")


class DashboardTab(AuditBase, table=True):
    __tablename__ = "dashboard_tab"

    dashboard_id: str = Field(foreign_key="dashboard.id", max_length=36, nullable=False, index=True)
    name: str = Field(max_length=120, nullable=False)
    position: int = Field(default=0, nullable=False)

    dashboard: Optional[Dashboard] = Relationship(back_populates="tabs")
    cards: list["DashboardCard"] = Relationship(back_populates="tab")


class DashboardCard(AuditBase, table=True):
    __tablename__ = "dashboard_card"

    dashboard_id: str = Field(foreign_key="dashboard.id", max_length=36, nullable=False, index=True)
    tab_id: str = Field(foreign_key="dashboard_tab.id", max_length=36, nullable=False, index=True)
    saved_query_id: str = Field(
        foreign_key="saved_query.id", max_length=36, nullable=False, index=True
    )
    position: int = Field(default=0, nullable=False)
    chart_type: str = Field(default="table", max_length=20, nullable=False)
    chart_config: Optional[str] = Field(default=None, sa_type=Text, nullable=True)

    dashboard: Optional[Dashboard] = Relationship(back_populates="cards")
    tab: Optional[DashboardTab] = Relationship(back_populates="cards")
    saved_query: Optional[SavedQuery] = Relationship(back_populates="dashboard_cards")


# ---------------------------------------------------------------------------
# API schemas
# ---------------------------------------------------------------------------


class SavedQueryCreate(SQLModel):
    name: str = Field(max_length=255)
    description: Optional[str] = None
    sql: str


class SavedQueryUpdate(SQLModel):
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None
    sql: Optional[str] = None


class QueryUsageRead(SQLModel):
    dashboard_id: str
    dashboard_name: str
    chart_type: str


class SavedQueryRead(SQLModel):
    id: str
    name: str
    description: Optional[str]
    sql: str
    created_by: Optional[str]
    created_by_name: Optional[str] = None
    updated_by: Optional[str] = None
    updated_by_name: Optional[str] = None
    created_at: str
    updated_at: str
    used_on: list[QueryUsageRead] = []


class DashboardCreate(SQLModel):
    name: str = Field(max_length=255)
    description: Optional[str] = None


class DashboardUpdate(SQLModel):
    name: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = None


class DashboardRead(SQLModel):
    id: str
    name: str
    description: Optional[str]
    created_by: Optional[str]
    created_by_name: Optional[str] = None
    created_at: str
    card_count: int = 0
    card_names: list[str] = []


class DashboardTabCreate(SQLModel):
    name: str = Field(max_length=120)


class DashboardTabUpdate(SQLModel):
    name: Optional[str] = Field(default=None, max_length=120)
    position: Optional[int] = None


class DashboardCardCreate(SQLModel):
    saved_query_id: str
    position: Optional[int] = None
    chart_type: str = "table"
    chart_config: Optional[str] = None
    # Missing or "new" -> the card gets its own new tab (named by tab_name or
    # the saved query's name). Otherwise the id of an existing tab.
    tab_id: Optional[str] = None
    tab_name: Optional[str] = Field(default=None, max_length=120)


class DashboardCardUpdate(SQLModel):
    position: Optional[int] = None
    chart_type: Optional[str] = None
    chart_config: Optional[str] = None
    # Move the card: an existing tab id, or "new" for its own new tab.
    tab_id: Optional[str] = None


class DashboardCardRead(SQLModel):
    id: str
    dashboard_id: str
    tab_id: str
    saved_query_id: str
    position: int
    chart_type: str
    chart_config: Optional[str]
    saved_query: Optional[SavedQueryRead] = None


class DashboardTabRead(SQLModel):
    id: str
    dashboard_id: str
    name: str
    position: int
    cards: list[DashboardCardRead] = []


class DashboardWithCards(SQLModel):
    id: str
    name: str
    description: Optional[str]
    created_by: Optional[str]
    created_by_name: Optional[str] = None
    created_at: str
    cards: list[DashboardCardRead] = []
    tabs: list[DashboardTabRead] = []


class SchemaTableRead(SQLModel):
    name: str
    columns: list[str]


class QueryRunResult(SQLModel):
    columns: list[str]
    rows: list[list]
    row_count: int
    truncated: bool
