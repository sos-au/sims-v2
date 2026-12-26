"""Database engine and session factory."""

from collections.abc import Generator

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings
from app.core.sqlite import (
    configure_sqlite_connection,
    engine_connect_args,
    is_sqlite_url,
)

# The SQLite pool has no cap of its own (see max_overflow below), so the server
# caps open connections instead: uvicorn answers 503 at once when this many
# connections are open.
SERVER_CONCURRENCY_LIMIT = 200


def create_configured_engine(db_url: str, *, echo: bool = False) -> Engine:
    kwargs: dict[str, object] = {
        "echo": echo,
        "connect_args": engine_connect_args(db_url),
    }
    if is_sqlite_url(db_url):
        # A request keeps its connection between worker-thread steps. With a
        # capped pool, waiting requests can hold every worker thread, so the
        # requests that own a connection cannot finish and the app stalls.
        kwargs.update(max_overflow=-1)
    else:
        kwargs.update(pool_pre_ping=True, pool_recycle=3600)
    configured_engine = create_engine(db_url, **kwargs)
    if is_sqlite_url(db_url):
        event.listen(configured_engine, "connect", configure_sqlite_connection)
    return configured_engine


engine = create_configured_engine(settings.DB_URL)


def create_db_and_tables() -> None:
    """Create all tables — used in tests and initial setup only. Prefer Alembic for production."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
