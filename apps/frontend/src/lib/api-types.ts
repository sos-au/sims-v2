/**
 * TypeScript types mirroring the live SIMS backend (http://localhost:8000/api/v1).
 * Verified against the running API on 2026-06-05.
 */

export type RotationAction =
  "KEEP" | "ROTATE" | "NEW" | "DISCONTINUE" | "REMOVE_FROM_WAITLIST";
export type ProposalStatus = "DRAFT" | "CONFIRMED";

export interface Centre {
  id: string;
  name: string;
  code: string;
  state: string;
  centre_type: "PARENT" | "SATELLITE";
  parent_centre_id?: string | null;
  timezone: string;
  street_address?: string | null;
  suburb?: string | null;
  postcode?: string | null;
  is_active: boolean;
  notes?: string | null;
}

export interface SevaAreaNode {
  id: string;
  parent_id: string | null;
  event_type_id: string | null;
  name: string;
  code: string;
  depth: number;
  is_active: boolean;
  children: SevaAreaNode[];
}

export interface AreaRef {
  category: string | null;
  area: string | null;
  sub_area: string | null;
}

/** Aggregated lead-feedback summary attached to a proposal (list endpoint only). */
export interface ProposalFeedback {
  count: number;
  avg_rating: number | null;
  wants_to_continue: boolean | null;
  can_attend_wednesday: boolean | null;
  recommends_actions: RotationAction[];
  comments: string[]; // lead feedback free-text comments
}

export interface RotationProposal {
  id: string;
  rotation_cycle_id: string;
  member_id: string;
  first_name: string | null;
  last_name: string | null;
  gender: string | null;
  photo_url: string | null; // /api/v1/files/{id} from the member's photo, or null
  since_year: number | null;
  current_area: AreaRef | null;
  proposed_area: AreaRef | null;
  current_seva_area_id: string | null;
  proposed_seva_area_id: string | null;
  role: string | null; // current seva role (LEAD / ASSISTANT_COORDINATOR / …)
  proposed_role: string | null;
  sevadar_id: string | null;
  attendance_12m: number; // distinct attendance days in the last 12 months
  seva_since: string | null; // start of current unbroken seva run (ISO date), from attendance
  seva_continuous_months: number | null; // months served continuously since last break
  seva_on_break: boolean; // no attendance for >6 months (currently on a break)
  age: number | null; // from-waitlist proposals
  suburb: string | null; // from-waitlist proposals
  caller_comments: string[]; // waitlist contact-log notes, newest first
  current_seva_start_date: string | null;
  action: RotationAction;
  from_waitlist: boolean;
  waitlist_entry_id: string | null;
  discontinuation_reason: string | null;
  status: ProposalStatus;
  confirmed_at: string | null;
  comments: string | null;
  feedback: ProposalFeedback | null;
}

export interface RotationCycle {
  id: string;
  centre_id: string;
  category_area_id: string;
  name: string;
  cycle_year: number;
  status: string;
  opens_at: string | null;
  target_close_at: string | null;
  confirmed_at: string | null;
  notes: string | null;
  total_proposals: number;
  confirmed_proposals: number;
  by_action: Partial<Record<RotationAction, number>>;
}

export interface Sevadar {
  id: string;
  member_id: string;
  legacy_sevadar_id: number | null;
  first_name: string | null;
  last_name: string | null;
  gender: string | null;
  mobile: string | null;
  status: string;
  role: string | null;
  centre_id: string;
  seva_continuous_start_date: string | null;
  current_seva: {
    category: string | null;
    area: string | null;
    sub_area: string | null;
    seva_area_id: string | null;
  } | null;
  photo_url: string | null; // /api/v1/files/{id} relative path, or null
}

export interface SevadarListResponse {
  total: number;
  items: Sevadar[];
}

/** GET /sevadars/{id} — enriched, fetched by ID (not centre-scoped). */
export type CertStatus = "VALID" | "EXPIRING" | "EXPIRED" | "NONE";

export interface CertItem {
  name: string;
  id_number: string | null;
  expiry_date: string | null;
  status: CertStatus;
}

export interface EmergencyContact {
  name: string;
  phone: string | null;
  relationship: string | null;
  is_primary: boolean;
  notes: string | null;
}

export interface SevaHistoryItem {
  category: string | null;
  area: string | null;
  sub_area: string | null;
  role: string | null;
  status: string; // ACTIVE | CLOSED | INACTIVE
  start_date: string | null;
  end_date: string | null;
}

/** GET /sevadars/{id}/seva — one managed seva row (carries its id for edit/finish). */
export interface SevaRecord {
  id: string;
  seva_area_id: string;
  category: string | null;
  area: string | null;
  sub_area: string | null;
  role: string; // SEVADAR | COORDINATOR | ASSISTANT_COORDINATOR | LEAD
  status: string; // ACTIVE | INACTIVE | CLOSED
  start_date: string | null;
  end_date: string | null;
  event_id: string;
  event_name: string | null;
}

/** Body for POST /sevadars/{id}/seva — event is auto-resolved server-side. */
export interface SevaCreate {
  seva_area_id: string;
  role: string;
  start_date?: string | null;
}

/** Body for PATCH /seva/{id} — serves both edit and finish (CLOSED + end_date). */
export interface SevaUpdate {
  seva_area_id?: string;
  role?: string;
  start_date?: string | null;
  end_date?: string | null;
  status?: string;
}

export interface SevadarDetail extends Sevadar {
  title: string | null;
  middle_name: string | null;
  mobile: string | null;
  alt_phone: string | null;
  email: string | null;
  centre_name: string | null;
  suburb: string | null;
  state: string | null;
  birth_year: number | null;
  year_initiated: number | null;
  is_initiated: boolean;
  current_occupation: string | null;
  contact_preference: string | null;
  comments: string | null;
  induction_completed: boolean;
  induction_completed_at: string | null;
  verified: boolean;
  general_comments: string | null;
  availability: string[];
  languages: string[];
  certificates: CertItem[];
  emergency_contacts: EmergencyContact[];
  seva_history: SevaHistoryItem[];
  qr_code: string | null;
  has_previous_qr_code: boolean;
  missing_required_documents: string[];
}

// ---- Sangat (community members + households) ----
export interface MemberListItem {
  id: string;
  first_name: string | null;
  last_name: string | null;
  gender: string | null;
  mobile: string | null;
  status: string;
  suburb: string | null;
  is_sevadar: boolean;
  sevadar_id: string | null;
  seva_area: string | null;
  family_id: string | null;
  family_label: string | null;
  age: number | null;
  photo_url: string | null; // /api/v1/files/{id} relative path, or null
}

export interface MembersResponse {
  total: number;
  items: MemberListItem[];
}

export interface HouseholdMember {
  id: string;
  first_name: string | null;
  last_name: string | null;
  is_sevadar: boolean;
}

export interface MemberDetail extends MemberListItem {
  email: string | null;
  alt_phone: string | null;
  title: string | null;
  middle_name: string | null;
  contact_preference: string;
  comments: string | null;
  birth_year: number | null;
  current_occupation: string | null;
  on_waitlist: boolean;
  waitlist_entry_id: string | null;
  household: HouseholdMember[];
}

export interface FamilyMemberRef {
  id: string;
  first_name: string | null;
  last_name: string | null;
  is_sevadar: boolean;
  relationship: string | null;
}

export interface FamilyItem {
  id: string;
  suburb: string | null;
  state: string | null;
  postcode: string | null;
  centre_id: string | null;
  member_count: number;
  sevadar_count: number;
  members: FamilyMemberRef[];
}

/** Signals that a waitlist entry already has a rotation proposal somewhere. */
export interface WaitlistAllocation {
  cycle_id: string;
  cycle_name: string;
  cycle_status: string;
}

export interface WaitlistEntry {
  id: string;
  member_id: string;
  first_name: string | null;
  last_name: string | null;
  gender: string | null;
  birth_year: number | null;
  suburb: string | null;
  photo_url: string | null; // /api/v1/files/{id} from the member's photo, or null
  centre_id: string;
  waitlist_type_id: string | null;
  position: number | null;
  status: string;
  wednesday_available: boolean | null;
  transport_mode: string | null;
  original_waitlisted_at: string | null;
  is_available: boolean | null;
  notes: string | null;
  assigned_caller: string | null;
  assigned_caller_id: string | null;
  contact_count: number;
  allocation: WaitlistAllocation | null;
}

export interface WaitlistListResponse {
  total: number;
  years: number[]; // distinct years added, for the year filter
  birth_years: number[]; // distinct member years-of-birth, for the YOB filter
  items: WaitlistEntry[];
}

// ---- Waitlist detail (GET /waitlist/{id}) ----
export type ContactMethod = "CALL" | "SMS" | "EMAIL" | "IN_PERSON";
export type ContactOutcome =
  "NO_ANSWER" | "LEFT_MESSAGE" | "SPOKE" | "DECLINED" | "ACCEPTED";

/** A user available to be assigned as a caller — {id, name}. */
export interface Caller {
  id: string;
  name: string;
}

export interface ContactAttempt {
  id: string;
  method: ContactMethod | null;
  outcome: ContactOutcome | null;
  notes: string | null;
  attempted_at: string; // ISO
  by_name: string | null;
}

/** Enriched waitlist detail — member projection + caller + contact log. */
export interface WaitlistDetail {
  id: string;
  member_id: string;
  position: number;
  status: string;
  wednesday_available: boolean | null;
  transport_mode: string | null;
  has_family_dependent: boolean | null;
  family_arrangement: string | null;
  planned_leave_6m: boolean | null;
  original_waitlisted_at: string; // ISO
  is_available: boolean | null;
  notes: string | null;
  removed_at: string | null; // ISO; set when status -> REMOVED
  first_name: string | null;
  last_name: string | null;
  gender: string | null;
  mobile: string | null;
  email: string | null;
  suburb: string | null;
  birth_year: number | null;
  photo_url: string | null; // /api/v1/files/{id} from the member's photo, or null
  is_sevadar: boolean;
  sevadar_id: string | null;
  assigned_caller: Caller | null;
  contact_attempts: ContactAttempt[];
  allocation: WaitlistAllocation | null;
}

/** Body for POST /waitlist/{id}/contact-attempts. */
export interface ContactAttemptCreate {
  method: ContactMethod;
  notes?: string | null;
  outcome?: string | null;
}

/** Body for PATCH /waitlist/{id} — assign a caller or change status. */
export interface WaitlistEntryUpdate {
  assigned_caller_id?: string | null;
  status?: string;
  planned_leave_6m?: boolean | null;
}

/** Body for PUT /rotation/proposals/{id} — change the action or proposed area. */
export interface ProposalUpdate {
  action?: RotationAction;
  proposed_seva_area_id?: string | null;
  proposed_role?: string | null;
  comments?: string | null;
  discontinuation_reason?: string | null;
}

/** Result of POST /rotation/cycles/{id}/feedback/upload (xlsx import). */
export interface FeedbackUploadResult {
  matched: number;
  unmatched: number;
  created: number;
  updated: number;
  unmatched_names: string[];
}

// ---- Attendance (linked to the sevadar, not a seva) ----
export type AttendanceSource = "MANUAL" | "QR" | "LEGACY";

export interface AttendanceRecord {
  id: string;
  sevadar_id: string;
  seva_area: string | null;
  scheduled_time: string | null;
  start_time: string | null;
  end_time: string | null;
  duration_minutes: number | null;
  source: AttendanceSource;
}

export interface AttendanceSummary {
  total_sessions: number;
  total_hours: number;
  last_attended: string | null;
  sessions_this_year: number;
  first_attended: string | null;
}

export interface AttendanceListResponse {
  total: number;
  summary: AttendanceSummary;
  items: AttendanceRecord[];
}

/** Body for POST /sevadars/{id}/attendance — record attendance / check-in. */
export interface AttendanceCreate {
  start_time?: string | null;
  end_time?: string | null;
  scheduled_time?: string | null;
  source?: AttendanceSource;
  seva_area_id?: string | null;
}

export type AttendanceStatus = "NONE" | "CHECKED_IN" | "CHECKED_OUT";
export interface AttendanceTodayStatus {
  status: AttendanceStatus;
  attendance_id: string | null;
  start_time: string | null;
  end_time: string | null;
}

// ---- Attendance dashboard (aggregated) ----
export interface MonthCount {
  month: string; // 'YYYY-MM'
  sessions: number;
}
export interface AreaCount {
  seva_area_id: string | null;
  name: string; // 'General' when no specific area
  sessions: number;
}
export interface SevadarCount {
  sevadar_id: string;
  name: string;
  sessions: number;
  months: Record<string, number>; // 'YYYY-MM' -> sessions that month
}
export interface AttendanceDashboard {
  total_sessions: number;
  distinct_sevadars: number;
  period_from: string | null;
  period_to: string | null;
  by_month: MonthCount[];
  by_area: AreaCount[];
  by_sevadar: SevadarCount[];
  categories: string[];
}
