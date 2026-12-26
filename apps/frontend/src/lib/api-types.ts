import type { components } from "../../../../packages/api-contracts/openapi-types";

type ApiSchema<Name extends keyof components["schemas"]> =
  components["schemas"][Name];

export type PrashadEvent = ApiSchema<"SessionInfo">;
export type PrashadArea = ApiSchema<"PrashadArea">;
export type PrashadPerson = ApiSchema<"Attendee">;
export type PrashadRoster = ApiSchema<"PrashadRoster">;
export type PrashadPass = ApiSchema<"PrashadPass">;
export type PrashadGuest = ApiSchema<"FamilyGuest">;
export type PrashadSevadar = ApiSchema<"PrashadSevadar">;
export type PrashadAction = ApiSchema<"RegistrationAction">["action"];

export type RotationAction = ApiSchema<"ProposalAction">;
export type ProposalStatus = ApiSchema<"ProposalStatus">;
export type SevaRole = ApiSchema<"SevaRole">;
export type Gender = ApiSchema<"GenderEnum">;
export type Title = ApiSchema<"TitleEnum">;
export type ContactPreference = ApiSchema<"ContactPreference">;
export type Centre = ApiSchema<"CentreRead">;
export type TourEoiSettings = ApiSchema<"TourEoiSettingsRead">;
export type TourEoiSettingsWrite = ApiSchema<"TourEoiSettingsWrite">;
export type TourEoiLocationMapping = ApiSchema<"TourEoiLocationMapping">;
export type CentreClassification = ApiSchema<"CentreClassification">;
export type CentreHierarchyRole = ApiSchema<"CentreHierarchyRole">;
export type AustralianState = ApiSchema<"AustralianState">;
export type CentreCreate = ApiSchema<"CentreCreate">;
export type CentreUpdate = ApiSchema<"CentreUpdate">;
export type SevaAreaNode = ApiSchema<"SevaAreaRead">;
export type AreaRef = ApiSchema<"RotationAreaRef">;
export type ProposalFeedback = ApiSchema<"ProposalFeedbackRead">;
export type RotationProposal = ApiSchema<"RotationProposalBoardRead">;
export type RotationCycle = ApiSchema<"CycleSummary">;
export type Sevadar = ApiSchema<"SevadarListItem">;
export type SevadarListResponse = ApiSchema<"SevadarListResponse">;
export type CertStatus = ApiSchema<"CertItem">["status"];
export type CertItem = ApiSchema<"CertItem">;
export type EmergencyContact = ApiSchema<"EmergencyContactItem">;
export type SevaHistoryItem = ApiSchema<"SevaHistoryItem">;
export type SevaRecord = ApiSchema<"SevaRecord">;
export type SevaCreate = ApiSchema<"SevaCreateBody">;
export type SevaUpdate = ApiSchema<"SevaUpdateBody">;
export type SevaAssignmentRow = ApiSchema<"SevaAssignmentRow">;
export type SevaAssignmentListResponse =
  ApiSchema<"SevaAssignmentListResponse">;
export type SevadarDetail = ApiSchema<"SevadarDetail">;
export type SangatStatus =
  | "ACTIVE"
  | "INACTIVE"
  | "LEFT_COUNTRY"
  | "OPTOUT"
  | "MOVED_INTERSTATE"
  | "UNREACHABLE_BY_PHONE";
export type SangatListItem = Omit<ApiSchema<"SangatListItem">, "status"> & {
  status: SangatStatus;
};
export type SangatListResponse = Omit<
  ApiSchema<"SangatListResponse">,
  "items"
> & {
  items: SangatListItem[];
};
export type HouseholdSangat = ApiSchema<"HouseholdSangat">;
export type FamilySangatRef = ApiSchema<"FamilySangatItem">;
export type SangatDetail = Omit<ApiSchema<"SangatDetail">, "status"> & {
  status: SangatStatus;
};
export type FamilyItem = ApiSchema<"FamilyItem">;
export type PhoneTreeFile = ApiSchema<"PhoneTreeFileRead">;
export type WaitlistAllocation = ApiSchema<"WaitlistAllocation">;
export type WaitlistEntry = ApiSchema<"WaitlistListItem">;
export type WaitlistListResponse = ApiSchema<"WaitlistListResponse">;
export type ContactMethod = ApiSchema<"ContactMethod">;
export type ContactOutcome = ApiSchema<"ContactOutcome">;
export type Caller = ApiSchema<"CallerRef">;
export type ContactAttempt = ApiSchema<"ContactAttemptRead">;
export type WaitlistDetail = ApiSchema<"WaitlistDetail">;
export type ContactAttemptCreate = ApiSchema<"ContactAttemptCreate">;
export type WaitlistEntryUpdate = ApiSchema<"WaitlistEntryUpdate">;
export type ProposalUpdate = ApiSchema<"RotationProposalUpdate">;
export type FeedbackUploadResult = ApiSchema<"FeedbackUploadResult">;
export type FeedbackBody = ApiSchema<"LeadFeedbackCreate">;
export type AttendanceSource = ApiSchema<"AttendanceSource">;
export type AttendanceRecord = ApiSchema<"AttendanceRecord">;
export type AttendanceSummary = ApiSchema<"AttendanceSummary">;
export type AttendanceListResponse = ApiSchema<"AttendanceListResponse">;
export type AttendanceCreate = ApiSchema<"AttendanceCreate">;
export type AttendanceVoidRequest = ApiSchema<"AttendanceVoidRequest">;
export type AttendanceCorrectRequest = ApiSchema<"AttendanceCorrectRequest">;
export type AttendanceStatus = ApiSchema<"AttendanceTodayStatus">["status"];
export type AttendanceTodayStatus = ApiSchema<"AttendanceTodayStatus">;
export type QrCredentialCheckInRequest =
  ApiSchema<"QrCredentialCheckInRequest">;
export type QrCredentialResolveRequest =
  ApiSchema<"QrCredentialResolveRequest">;
export type QrCredentialResolveResponse =
  ApiSchema<"QrCredentialResolveResponse">;
export type QrCredentialPreviewRequest =
  ApiSchema<"QrCredentialPreviewRequest">;
export type QrCheckInPreviewResponse = ApiSchema<"QrCheckInPreviewResponse">;
export type CheckInGateRead = ApiSchema<"CheckInGateRead">;
export type CheckInRuleRead = ApiSchema<"CheckInRuleRead">;
export type CheckInRuleUpsert = ApiSchema<"CheckInRuleUpsert">;
export type MonthCount = ApiSchema<"MonthCount">;
export type AreaCount = ApiSchema<"AreaCount">;
export type SevadarCount = ApiSchema<"SevadarCount">;
export type AttendanceDashboard = ApiSchema<"AttendanceDashboard">;
export type SangatEvent = ApiSchema<"EventRead">;
export type EventRead = ApiSchema<"EventRead">;
export type EventCreate = ApiSchema<"EventCreate">;
export type EventUpdate = ApiSchema<"EventUpdate">;
export type SangatAttendanceRecord = ApiSchema<"SangatAttendanceRecord">;
export type SangatAttendanceCreate = ApiSchema<"SangatAttendanceCreate">;
export type SangatAttendanceUpdate = ApiSchema<"SangatAttendanceUpdate">;
export type SangatAttendanceListResponse =
  ApiSchema<"SangatAttendanceListResponse">;
export type AuditLogEntry = ApiSchema<"AuditLogRead">;
export type AuditLogListResponse = ApiSchema<"AuditLogListResponse">;
export type AuditFilterOptions = ApiSchema<"AuditFilterOptions">;
export type CurrentUser = ApiSchema<"MeResponse">;
export type TourAllocationWorkspace = ApiSchema<"TourAllocationWorkspace">;
export type TourEventSevaPreview = ApiSchema<"TourEventSevaPreview">;
export type TourEventSevaResult = ApiSchema<"TourEventSevaResult">;
export type TourEventSevaRoster = ApiSchema<"TourEventSevaRoster">;
export type TourContactImportResult = ApiSchema<"TourContactImportResult">;
export type TourContactMatchPreview = ApiSchema<"TourContactMatchPreview">;
export type TourContactMatchConfirm = ApiSchema<"TourContactMatchConfirm">;
export type TourContactMatchResult = ApiSchema<"TourContactMatchResult">;
export type TourAllocationSetup = ApiSchema<"TourAllocationSetup">;
export type TourAllocationStarted = ApiSchema<"TourAllocationStarted">;
export type TourAllocationCreate = ApiSchema<"TourAllocationCreate">;
export type TourAllocationUpdate = ApiSchema<"TourAllocationUpdate">;
export type TourAllocationBulkCreate = ApiSchema<"TourAllocationBulkCreate">;
export type TourAllocationBulkRemove = ApiSchema<"TourAllocationBulkRemove">;
export type TourAvailabilityPreview = ApiSchema<"TourAvailabilityPreview">;
export type TourAvailabilityResult = ApiSchema<"TourAvailabilityResult">;
export type AllocationGuest = ApiSchema<"ReviewedGuest">;
export type GuestMatchOption = ApiSchema<"GuestPerson">;
export type GuestPage = ApiSchema<"GuestPage">;
export type IdentifierSearchResult = ApiSchema<"IdentifierSearchResult">;
export type IdentifierSearchResponse = ApiSchema<"IdentifierSearchResponse">;
export type EventTypeOption = ApiSchema<"EventTypeOption">;
export type SevaAreaCreateBody = ApiSchema<"SevaAreaCreate">;
export type SevaAreaUpdateBody = ApiSchema<"SevaAreaUpdate">;
export type CertificateInput = ApiSchema<"CertEdit">;
export type EmergencyContactInput = ApiSchema<"EmergencyContactEdit">;
export type SevadarUpdate = ApiSchema<"SevadarUpdate">;
export type SevadarRegister = ApiSchema<"SevadarRegister">;
export type CatalogItem = ApiSchema<"CatalogItem">;
export type LanguageCatalogItem = ApiSchema<"LanguageCatalogItem">;
export type DocumentType = ApiSchema<"SevadarDocumentTypeRead">;
export type DocumentTypeCreate = ApiSchema<"SevadarDocumentTypeCreate">;
export type DocumentTypeUpdate = ApiSchema<"SevadarDocumentTypeUpdate">;
export type SevadarDocumentRecord = ApiSchema<"SevadarDocumentRead">;
export type UserRef = ApiSchema<"UserRef">;
export type RoleAssigneeRef = ApiSchema<"RoleAssigneeRef">;
export type UserDirectoryItem = ApiSchema<"UserDirectoryItem">;
export type UserProvisioningCentre = ApiSchema<"UserProvisioningCentre">;
export type UserCreate = ApiSchema<"UserCreate">;
export type UserCreateResponse = ApiSchema<"UserCreateResponse">;
export type AdminPasswordReset = ApiSchema<"AdminPasswordReset">;
export type UserStatusUpdate = ApiSchema<"UserStatusUpdate">;
export type UserRoleAssignment = ApiSchema<"UserRoleAssignment">;
export type UserRoleAssignmentPage = ApiSchema<"UserRoleAssignmentPage">;
export type RoleAssignmentCreate = ApiSchema<"RoleAssignmentCreate">;
export type RoleCentresSet = ApiSchema<"RoleCentresSet">;
export type RoleCentresResult = ApiSchema<"RoleCentresResult">;
export type PermissionCatalogueItem = ApiSchema<"PermissionCatalogueItem">;
export type RoleCentreRef = ApiSchema<"RoleCentreRef">;
export type RoleCatalogueItem = ApiSchema<"RoleCatalogueItem">;
export type RoleCatalogueResponse = ApiSchema<"RoleCatalogueResponse">;
export type RoleCreate = ApiSchema<"RoleCreate">;
export type RoleUpdate = ApiSchema<"RoleUpdate">;
export type RoleClone = ApiSchema<"RoleClone">;
export type CertificateType = ApiSchema<"CertificateTypeRead">;
export type CertificateTypeCreate = ApiSchema<"CertificateTypeCreate">;
export type CertificateTypeUpdate = ApiSchema<"CertificateTypeUpdate">;
export type SangatUpdate = Omit<ApiSchema<"SangatUpdate">, "status"> & {
  status?: SangatStatus | null;
};
export type SangatCreate = ApiSchema<"SangatCreate2">;
export type WaitlistPatch = ApiSchema<"WaitlistEntryUpdate">;
export type RotationCategory = ApiSchema<"CategoryOption">;
export type CreateCycleBody = ApiSchema<"CycleCreateRequest">;
export type FinaliseAllResult = ApiSchema<"FinaliseAllResponse">;
export type SuburbOption = ApiSchema<"SuburbOption">;
export type AllocationReportResponse = ApiSchema<"AllocationReportResponse">;
export type AllocationReportRow = ApiSchema<"AllocationReportRow">;
export type AllocationDemandPeopleResponse =
  ApiSchema<"AllocationDemandPeople">;
export type AllocationReportSummary = ApiSchema<"AllocationReportSummary">;
export type ComplianceReportResponse = ApiSchema<"ComplianceReportResponse">;
export type ComplianceReportSummary = ApiSchema<"ComplianceReportSummary">;
export type ComplianceInductionRow = ApiSchema<"ComplianceInductionRow">;
export type ComplianceCertificateRow = ApiSchema<"ComplianceCertificateRow">;
export type InductionReportResponse = ApiSchema<"InductionReportResponse">;
export type InductionReportRow = ApiSchema<"InductionReportRow">;
export type InductionReportSummary = ApiSchema<"InductionReportSummary">;
export type CertificateReportResponse = ApiSchema<"CertificateReportResponse">;
export type CertificateReportRow = ApiSchema<"CertificateReportRow">;
export type CertificateReportSummary = ApiSchema<"CertificateReportSummary">;
export type IdCardStatus = ApiSchema<"IdCardStatus">;
export type CardHistory = ApiSchema<"CardHistoryRead">;
export type IdCardRead = ApiSchema<"IdCardRead">;
export type IdCardDetail = ApiSchema<"IdCardDetail">;
export type IdCardListResponse = ApiSchema<"IdCardListResponse">;
export type IdCardTransition = ApiSchema<"IdCardTransition">;
export type IdCardBulkTransition = ApiSchema<"IdCardBulkTransition">;
export type CardBulkCommentRequest = ApiSchema<"CardBulkCommentRequest">;
export type IdCardBulkTransitionResponse =
  ApiSchema<"IdCardBulkTransitionResponse">;
export type PaperPrintRequest = ApiSchema<"PaperPrintRequest">;
export type QrResetRequest = ApiSchema<"QrResetRequest">;
export type QrResetUndoRequest = ApiSchema<"QrResetUndoRequest">;
export type SevaDemandRow = ApiSchema<"SevaDemandRead">;
export type SevaDemandCreate = ApiSchema<"SevaDemandCreate">;
export type SevaDemandUpdate = ApiSchema<"SevaDemandUpdate">;
export type ReportEvent = ApiSchema<"EventRead">;
export type MfaStatusResponse = ApiSchema<"MfaStatusResponse">;
export type MfaEnrolBegin = ApiSchema<"MfaEnrolBegin">;
export type MfaEnrolBeginRequest = ApiSchema<"MfaEnrolBeginRequest">;
export type MfaEnrolConfirm = ApiSchema<"MfaEnrolConfirm">;
export type MfaEnrolConfirmResponse = ApiSchema<"MfaEnrolConfirmResponse">;
export type MfaChallengeRequest = ApiSchema<"MfaChallengeRequest">;
export type TourEoiCentre = ApiSchema<"TourEoiCentreRead">;
export type TourEoiRun = ApiSchema<"TourEoiRunRead">;
export type TourEoiStatus = ApiSchema<"TourEoiStatusRead">;
export type TourEoiExistingSeva = ApiSchema<"TourEoiExistingSevaRead">;
export type TourEoiQuestion = ApiSchema<"TourEoiQuestionRead">;
export type TourEoiAnswer = ApiSchema<"TourEoiAnswerRead">;
export type TourEoiLastTourSeva = ApiSchema<"TourEoiLastTourSevaRead">;
export type TourEoiTourSeva = ApiSchema<"TourEoiTourSevaRead">;
export type TourEoiRowSubmission = ApiSchema<"TourEoiRowSubmissionRead">;
export type TourEoiSevadarRow = ApiSchema<"TourEoiSevadarRowRead">;
export type TourEoiSevadarCounts = ApiSchema<"TourEoiSevadarCountsRead">;
export type TourEoiSevadarList = ApiSchema<"TourEoiSevadarListResponse">;
export type TourEoiSevaAreaOption = ApiSchema<"TourEoiSevaAreaOptionRead">;
export type TourEoiAreaCoverage = ApiSchema<"TourEoiAreaCoverageRead">;
export type TourEoiCoverage = ApiSchema<"TourEoiCoverageResponse">;
export type AttendanceReviewCreate = ApiSchema<"AttendanceReviewCreate">;
export type AttendanceReviewEntryRead = ApiSchema<"AttendanceReviewEntryRead">;
export type AttendanceReviewPage = ApiSchema<"AttendanceReviewPage">;
export type AttendanceReviewCount = ApiSchema<"AttendanceReviewCount">;
export type AttendanceReviewBulkResult =
  ApiSchema<"AttendanceReviewBulkResult">;
export type AttendanceReviewBulkResponse =
  ApiSchema<"AttendanceReviewBulkResponse">;
export type AttendanceReviewSettingsBody =
  ApiSchema<"AttendanceReviewSettingsBody">;
