"""Database engine and session factory."""

from collections.abc import Generator

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings
from app.core.sqlite import (
    configure_sqlite_connection,
    is_sqlite_url,
    sqlite_connect_args,
)


def create_configured_engine(db_url: str, *, echo: bool = False) -> Engine:
    configured_engine = create_engine(
        db_url,
        echo=echo,
        pool_pre_ping=True,
        pool_recycle=3600,
        connect_args=sqlite_connect_args(db_url),
    )
    if is_sqlite_url(db_url):
        event.listen(configured_engine, "connect", configure_sqlite_connection)
    return configured_engine


engine = create_configured_engine(settings.DB_URL, echo=settings.APP_ENV == "development")


def create_db_and_tables() -> None:
    """Create all tables — used in tests and initial setup only. Prefer Alembic for production."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
