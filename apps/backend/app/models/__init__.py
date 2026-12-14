"""Import all SQLModel table classes so SQLAlchemy's metadata is complete.

Any module that creates a Session and flushes/commits should import from here
(or import app.models) to avoid 'NoReferencedTableError' from unresolved FKs.
"""

from app.models.allocation_report import AllocationReportFilters  # noqa: F401
from app.models.attendance import AttendanceSource, SevadarAttendance  # noqa: F401
from app.models.attendance_intake import (  # noqa: F401
    TemporaryAttendanceSubject,
    TemporaryCardAssignment,
    TemporarySubjectAttendance,
)
from app.models.attendance_reconciliation import (  # noqa: F401
    AttendanceImportAction,
    AttendanceImportBatch,
    AttendanceIntakeRecord,
    AttendanceMatchCandidate,
    AttendanceReconciliationDecision,
    AttendanceSubjectLink,
    TemporaryCardOperation,
    TemporaryCardTransition,
)
from app.models.attendance_review import AttendanceReviewEntry  # noqa: F401
from app.models.audit_log import AuditDenialCoalesce, AuditLog  # noqa: F401
from app.models.centre import Centre  # noqa: F401
from app.models.check_in import CheckInRule  # noqa: F401
from app.models.comms import CommsAudience, CommsListEntry  # noqa: F401
from app.models.database_centre import DatabaseCentre  # noqa: F401
from app.models.dev_fixture import DevFixtureMarker  # noqa: F401
from app.models.duplicate_review import DuplicateReview  # noqa: F401
from app.models.family import Family, FamilySangat  # noqa: F401
from app.models.file import File  # noqa: F401
from app.models.hosted_guest import HostedGuestProfile  # noqa: F401
from app.models.id_card import (  # noqa: F401
    IdCard,
    IdCardBatch,
    IdCardBatchItem,
    IdCardEvent,
    IdCardTemplate,
)
from app.models.identifier_alias import (  # noqa: F401
    ExternalIdentifierAlias,
    IdentifierNamespace,
)
from app.models.legacy_configuration import LegacyConfigurationCode  # noqa: F401
from app.models.login_throttle import LoginThrottle  # noqa: F401
from app.models.mfa import MfaFactor, MfaRecoveryCode  # noqa: F401
from app.models.migration_provenance import MigrationProvenance  # noqa: F401
from app.models.operational_placement import SevadarOperationalPlacement  # noqa: F401
from app.models.person_deletion import (  # noqa: F401
    DeletionBlocker,
    DeletionGroup,
    DeletionOperation,
    DeletionOperationStatus,
    DeletionType,
    PersonDeletionPreflight,
)
from app.models.phone_tree import (  # noqa: F401
    PhoneTreeAssignment,
    PhoneTreeCaller,
    PhoneTreeCampaign,
    PhoneTreeTeam,
    PhoneTreeUpload,
)
from app.models.qr_credential import QrCredential  # noqa: F401
from app.models.reports_dashboard import (  # noqa: F401
    Dashboard,
    DashboardCard,
    DashboardTab,
    SavedQuery,
)
from app.models.rotation import (  # noqa: F401
    RotationCycle,
    RotationLeadFeedback,
    RotationProposal,
)
from app.models.sangat import Sangat, SangatAddress  # noqa: F401
from app.models.sangat_attendance import SangatAttendance  # noqa: F401
from app.models.seva import Seva  # noqa: F401
from app.models.seva_area import Event, EventType, SevaArea  # noqa: F401
from app.models.seva_demand import SevaDemand  # noqa: F401
from app.models.sevadar import (  # noqa: F401
    CertificateType,
    Sevadar,
    SevadarCertificate,
)
from app.models.sevadar_document import SevadarDocument, SevadarDocumentType  # noqa: F401
from app.models.suburb import Suburb  # noqa: F401
from app.models.system_setting import SystemSetting  # noqa: F401
from app.models.tour import (  # noqa: F401
    TourCycle,
    TourCycleAction,
    TourEoiBundle,
    TourEoiSource,
)
from app.models.tour_allocation import TourAllocation, TourAllocationContact  # noqa: F401
from app.models.tour_eoi import (  # noqa: F401
    TourEoiQuestion,
    TourEoiSubmission,
    TourEoiSyncRun,
)
from app.models.tour_eoi_settings import TourEoiFeedSettings  # noqa: F401
from app.models.tour_prashad import PrashadRegistration, PrashadReport, PrashadSession  # noqa: F401
from app.models.user import (  # noqa: F401
    AuthSession,
    IdentityAccount,
    LocalCredential,
    Permission,
    Role,
    RolePermission,
    User,
    UserCentreRole,
)
from app.models.waitlist import (  # noqa: F401
    WaitlistContactAttempt,
    WaitlistEntry,
    WaitlistSevaRestriction,
    WaitlistType,
)
