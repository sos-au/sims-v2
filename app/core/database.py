"""Database engine and session factory."""

from collections.abc import Generator

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings

# connect_args for PyMySQL: enforce utf8mb4 charset
engine = create_engine(
    settings.DB_URL,
    echo=settings.APP_ENV == "development",
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args={"charset": "utf8mb4"},
)


def create_db_and_tables() -> None:
    """Create all tables — used in tests and initial setup only. Prefer Alembic for production."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
