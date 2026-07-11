"""Alembic migration environment.

Imports all SQLModel table models so their metadata is registered before
autogenerate inspects the schema.
"""

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlmodel import SQLModel

# Add project root to path so `app` package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# ---------------------------------------------------------------------------
# Import all models to register their metadata
# ---------------------------------------------------------------------------
# noqa: F401 — imported for side-effects (SQLModel.metadata registration)
from app.models.audit_log import AuditLog  # noqa: F401
from app.models.centre import Centre  # noqa: F401
from app.models.file import File  # noqa: F401
from app.models.member import Member, MemberAddress  # noqa: F401
from app.models.rotation import RotationCycle, RotationLeadFeedback, RotationProposal  # noqa: F401
from app.models.sangat_attendance import SangatAttendance  # noqa: F401
from app.models.seva import Seva  # noqa: F401
from app.models.seva_area import Event, EventType, SevaArea  # noqa: F401
from app.models.sevadar import Sevadar  # noqa: F401
from app.models.sevadar_document import SevadarDocument, SevadarDocumentType  # noqa: F401
from app.models.user import Permission, Role, RolePermission, User, UserCentreRole  # noqa: F401
from app.models.waitlist import (  # noqa: F401
    WaitlistContactAttempt,
    WaitlistEntry,
    WaitlistSevaRestriction,
    WaitlistType,
)

# ---------------------------------------------------------------------------
# Alembic config
# ---------------------------------------------------------------------------

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata

# Override sqlalchemy.url from environment if set
db_url = os.getenv("DB_URL")
if db_url:
    config.set_main_option("sqlalchemy.url", db_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Mirror the app's TLS handling (app.core.database): managed MySQL (e.g. Azure)
    # requires TLS, so attach the CA bundle when DB_SSL_CA is set.
    connect_args: dict = {}
    ssl_ca = os.getenv("DB_SSL_CA")
    if ssl_ca:
        connect_args["ssl_ca"] = ssl_ca
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
