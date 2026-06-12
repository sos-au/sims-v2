"""Database engine and session factory."""

import os
from collections.abc import Generator

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings

# connect_args for PyMySQL: utf8mb4 + optional TLS. Set DB_SSL_CA to a CA bundle
# path (e.g. /etc/ssl/certs/ca-certificates.crt) to require verified TLS — needed
# for managed MySQL (Azure) where require_secure_transport is ON.
_connect_args: dict[str, object] = {"charset": "utf8mb4"}
_ssl_ca = os.getenv("DB_SSL_CA")
if _ssl_ca:
    _connect_args["ssl_ca"] = _ssl_ca

engine = create_engine(
    settings.DB_URL,
    echo=settings.APP_ENV == "development",
    pool_pre_ping=True,
    pool_recycle=3600,
    connect_args=_connect_args,
)


def create_db_and_tables() -> None:
    """Create all tables — used in tests and initial setup only. Prefer Alembic for production."""
    SQLModel.metadata.create_all(engine)


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
