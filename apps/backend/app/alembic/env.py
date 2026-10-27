"""Alembic migration environment.

Imports all SQLModel table models so their metadata is registered before
autogenerate inspects the schema.
"""

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, event, pool
from sqlmodel import SQLModel

# Add project root to path so `app` package is importable
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import settings  # noqa: E402
from app.core.sqlite import (  # noqa: E402
    configure_sqlite_connection,
    engine_connect_args,
    is_sqlite_url,
)
from app.models.attendance_intake import (  # noqa: F401
    TemporaryAttendanceSubject,
    TemporaryCardAssignment,
    TemporarySubjectAttendance,
)
from app.models.attendance_reconciliation import (  # noqa: F401
    AttendanceBulkChunk,
    AttendanceBulkOperation,
    AttendanceImportBatch,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectLink,
    TemporaryCardOperation,
    TemporaryCardTransition,
)

# ---------------------------------------------------------------------------
# Import all models to register their metadata
# ---------------------------------------------------------------------------
# noqa: F401 — imported for side-effects (SQLModel.metadata registration)
from app.models.audit_log import AuditLog  # noqa: F401
from app.models.centre import Centre  # noqa: F401
from app.models.dev_fixture import DevFixtureMarker  # noqa: F401
from app.models.duplicate_review import DuplicateReview  # noqa: F401
from app.models.file import File  # noqa: F401
from app.models.identifier_alias import ExternalIdentifierAlias, IdentifierNamespace  # noqa: F401
from app.models.login_throttle import LoginThrottle  # noqa: F401
from app.models.mfa import MfaFactor, MfaRecoveryCode  # noqa: F401
from app.models.qr_credential import QrCredential  # noqa: F401
from app.models.rotation import RotationCycle, RotationLeadFeedback, RotationProposal  # noqa: F401
from app.models.sangat import Sangat, SangatAddress  # noqa: F401
from app.models.sangat_attendance import SangatAttendance  # noqa: F401
from app.models.seva import Seva  # noqa: F401
from app.models.seva_area import Event, EventType, SevaArea  # noqa: F401
from app.models.seva_demand import SevaDemand  # noqa: F401
from app.models.sevadar import Sevadar  # noqa: F401
from app.models.sevadar_document import SevadarDocument, SevadarDocumentType  # noqa: F401
from app.models.system_setting import SystemSetting  # noqa: F401
from app.models.tour_eoi import TourEoiQuestion, TourEoiSubmission, TourEoiSyncRun  # noqa: F401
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

# Keep the supported test override, but do not accept a second DATABASE_URL source.
db_url = os.getenv("DB_URL") or settings.DB_URL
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
    url = config.get_main_option("sqlalchemy.url")
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=engine_connect_args(url),
    )
    if is_sqlite_url(url):
        event.listen(connectable, "connect", configure_sqlite_connection)
    with connectable.connect() as connection:
        try:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
        finally:
            # SQLite cannot enable foreign-key checks during an active transaction.
            # Restore them after Alembic commits or rolls back migrations that need
            # temporary parent-table reconstruction.
            if is_sqlite_url(url):
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
