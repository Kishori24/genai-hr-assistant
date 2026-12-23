import { createContext, useContext } from "react";
import { Sparkles, ArrowUpRight } from "lucide-react";
import type { ReactNode } from "react";

export type Message = { role: "user" | "assistant"; content: string };
export type Chat = {
  organizationId?: string;
  id: string;
  title: string;
  messages: Message[];
  date: number;
};
export type Doc = { id: string; file: File; kind: string; date: number };
export type Profile = {
  id: string;
  user_id: string;
  skills: string[];
  experience_years: number;
  location?: string;
  bio?: string;
  phone_number?: string;
  education?: string;
  updated_at: string;
};
export type Local = {
  chats: Chat[];
  docs: Doc[];
  extra: Record<string, string>;
  dark: boolean;
  alerts: boolean;
  seen: number;
};
export type OrgRole = "owner" | "admin" | "hr" | "employee";
export type Organization = {
  id: string;
  name: string;
  slug: string;
  industry?: string | null;
  description?: string | null;
  is_active: boolean;
  role: OrgRole;
  membership_id: string;
  employee_count: number;
  member_count: number;
  created_at: string;
  updated_at: string;
};
export type OrgSummary = {
  organization_id: string;
  organization_name: string;
  role: OrgRole;
  active_employees: number;
  on_leave_employees: number;
  inactive_employees: number;
  total_employees: number;
  active_members: number;
  departments_count: number;
  role_counts: Record<string, number>;
  pending_invitations: number | null;
  pending_ai_actions: number | null;
  recent_audit_events: number | null;
  computed_at: string;
};
export type OrgMember = {
  id: string;
  organization_id: string;
  user_id: string;
  full_name: string;
  email: string;
  role: OrgRole;
  status: string;
  created_at: string;
  updated_at: string;
};
export type Employee = {
  id: string;
  organization_id: string;
  user_id?: string | null;
  membership_id?: string | null;
  employee_code?: string | null;
  full_name: string;
  email: string;
  job_title?: string | null;
  department?: string | null;
  location?: string | null;
  role?: string | null;
  status: "active" | "on_leave" | "inactive";
  joined_at?: string | null;
  created_at: string;
  updated_at: string;
};
export type EmployeeDirectory = {
  items: Employee[];
  total: number;
  active_count: number;
  on_leave_count: number;
  inactive_count: number;
  departments: string[];
};
export type Invitation = {
  id: string;
  organization_id: string;
  email: string;
  full_name?: string | null;
  role: OrgRole;
  department?: string | null;
  job_title?: string | null;
  status: string;
  expires_at: string;
  accepted_at?: string | null;
  revoked_at?: string | null;
  created_at: string;
};
export type AIActionPlan = {
  id: string;
  organization_id: string;
  action_type: string;
  raw_instruction: string;
  status: string;
  parsed_params: {
    email?: string | null;
    role?: string | null;
    full_name?: string | null;
    department?: string | null;
    job_title?: string | null;
  };
  missing_fields: string[];
  clarification_message?: string | null;
  summary: string;
  expires_at: string;
  confirmed_at?: string | null;
  cancelled_at?: string | null;
  executed_at?: string | null;
  result_summary: Record<string, unknown>;
  created_at: string;
};
export type AIActionConfirmResult = {
  plan: AIActionPlan;
  already_executed: boolean;
  invitation?: Invitation | null;
  invite_code?: string | null;
  invite_url?: string | null;
};
export type AuditLogEntry = {
  id: string;
  organization_id: string;
  actor_user_id?: string | null;
  actor_name?: string | null;
  action: string;
  target_type: string;
  target_id?: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
};
export type JobStatus =
  | "draft"
  | "pending_approval"
  | "changes_requested"
  | "approved"
  | "published"
  | "closed";
export type EmploymentType =
  | "full_time"
  | "part_time"
  | "contract"
  | "internship"
  | "temporary";
export type ExperienceLevel =
  | "entry"
  | "mid"
  | "senior"
  | "lead"
  | "executive";
export type JobRequisition = {
  id: string;
  organization_id: string;
  organization_slug: string;
  slug: string;
  title: string;
  department?: string | null;
  description: string;
  skills: string[];
  headcount: number;
  location: string;
  employment_type: EmploymentType;
  experience_level: ExperienceLevel;
  experience_min_years?: number | null;
  experience_max_years?: number | null;
  salary_min?: number | null;
  salary_max?: number | null;
  salary_currency?: string | null;
  status: JobStatus;
  revision: number;
  review_notes?: string | null;
  created_by_user_id?: string | null;
  created_by_name?: string | null;
  submitted_by_name?: string | null;
  reviewed_by_name?: string | null;
  published_by_name?: string | null;
  closed_by_name?: string | null;
  submitted_at?: string | null;
  reviewed_at?: string | null;
  published_at?: string | null;
  closed_at?: string | null;
  created_at: string;
  updated_at: string;
  public_url?: string | null;
};
export type JobRequisitionList = {
  items: JobRequisition[];
  total: number;
  organization_slug: string;
  careers_board_url: string;
  status_counts: Record<JobStatus, number>;
  departments: string[];
};
export type PublicOrganizationInfo = {
  name: string;
  slug: string;
  industry?: string | null;
  description?: string | null;
};
export type PublicJob = {
  slug: string;
  title: string;
  department?: string | null;
  description: string;
  skills: string[];
  headcount: number;
  location: string;
  employment_type: EmploymentType;
  experience_level: ExperienceLevel;
  experience_min_years?: number | null;
  experience_max_years?: number | null;
  salary_min?: number | null;
  salary_max?: number | null;
  salary_currency?: string | null;
  published_at?: string | null;
};
export type PublicCareersBoard = {
  organization: PublicOrganizationInfo;
  jobs: PublicJob[];
  total: number;
  departments: string[];
  locations: string[];
  applications_enabled: boolean;
};
export type PublicJobDetail = {
  organization: PublicOrganizationInfo;
  job: PublicJob;
  applications_enabled: boolean;
};
export type ApplicationStatus = "applied" | "screening" | "shortlist_review";
export type NextApplicationStage = "screening" | "shortlist_review";
export type PendingApplicationTarget = {
  orgSlug: string;
  jobSlug: string;
};
export type SharedProfilePreview = {
  full_name: string;
  email: string;
  skills: string[];
  experience_years: number;
  education?: string | null;
  location?: string | null;
};
export type MyApplicationSummary = {
  id: string;
  status: ApplicationStatus;
  created_at: string;
  updated_at: string;
};
export type ApplicationPreview = {
  preview_token: string;
  organization: PublicOrganizationInfo;
  job: PublicJob;
  profile_ready: boolean;
  already_applied: boolean;
  existing_application?: MyApplicationSummary | null;
  shared_preview: SharedProfilePreview;
  excluded_fields: string[];
  consent_version: string;
  consent_text: string;
};
export type CandidateInterview = {
  starts_at: string;
  duration_minutes: number;
  meeting_details: string;
  status: "scheduled" | "completed" | "cancelled";
};
export type MyApplication = {
  interviews?: CandidateInterview[];
  id: string;
  organization_name: string;
  organization_slug: string;
  job_slug: string;
  job_title: string;
  job_department?: string | null;
  job_location: string;
  job_status: JobStatus;
  applicant_full_name: string;
  applicant_email: string;
  skills: string[];
  experience_years: number;
  education?: string | null;
  location?: string | null;
  cover_note?: string | null;
  shared_fields: string[];
  consent_version: string;
  consented_at: string;
  status: ApplicationStatus;
  status_updated_at?: string | null;
  created_at: string;
  updated_at: string;
};
export type MyApplicationList = {
  items: MyApplication[];
  total: number;
};
export type StaffApplicationJobOption = {
  id: string;
  title: string;
  slug: string;
  status: JobStatus;
  application_count: number;
};
export type StaffApplication = {
  can_manage_interviews?: boolean;
  scheduled_interview?: CandidateInterview | null;
  assigned_to_me?: boolean;
  id: string;
  organization_id: string;
  job_requisition_id: string;
  job_title: string;
  job_department?: string | null;
  job_location: string;
  job_slug: string;
  job_status: JobStatus;
  applicant_full_name: string;
  applicant_email: string;
  skills: string[];
  experience_years: number;
  education?: string | null;
  location?: string | null;
  cover_note?: string | null;
  shared_fields: string[];
  consent_version: string;
  consented_at: string;
  status: ApplicationStatus;
  revision: number;
  next_status?: NextApplicationStage | null;
  status_updated_by_name?: string | null;
  status_updated_at?: string | null;
  created_at: string;
  updated_at: string;
};
export type StaffApplicationList = {
  items: StaffApplication[];
  total: number;
  status_counts: Record<ApplicationStatus, number>;
  jobs: StaffApplicationJobOption[];
};
export type WorkspaceState = {
  user: { id: string; full_name: string; email: string; role?: string };
  profile: Profile;
  local: Local;
  save: (patch: Partial<Local> | ((current: Local) => Partial<Local>)) => void;
  api: (path: string, body?: unknown, method?: string) => Promise<any>;
  setProfile: (profile: Profile) => void;
  go: (page: string) => void;
  ask: (text: string, id?: string) => void;
  logout: () => void;
  clear: () => void;
  removeLocal: () => Promise<void>;
  token: string;
  storageKey: string;
  orgs: Organization[];
  activeOrg: Organization | null;
  orgsSupported: boolean;
  orgsLoading: boolean;
  orgsError: string;
  selectOrg: (orgId: string) => void;
  refreshOrgs: (preferOrgId?: string) => Promise<void>;
  pendingInviteToken: string;
  clearPendingInvite: () => void;
};
export const ORG_TAGLINE = "Hire Smarter. Manage Effortlessly. Work Humanly.";
export const isStaffRole = (role?: OrgRole | string | null) =>
  role === "owner" || role === "admin" || role === "hr";
export const Context = createContext<WorkspaceState>(null!);
export const useSpace = () => useContext(Context);
export function Panel({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <section className="box">
      <div className="row">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="blank">
      <Sparkles />
      {children}
    </div>
  );
}
export function LinkTo({ page }: { page: string }) {
  const { go } = useSpace();
  return (
    <button className="link" onClick={() => go(page)}>
      View all <ArrowUpRight />
    </button>
  );
}
export function download(file: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(file);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
export const date = (n: number) =>
  new Date(n).toLocaleDateString(undefined, { month: "short", day: "numeric" });
export const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Please try again.";
export function progress(p: Profile, l: Local) {
  return Math.round(
    ([
      true,
      p.location,
      p.phone_number,
      p.bio,
      p.education,
      p.skills.length,
      p.experience_years >= 0,
      l.extra.Projects,
      l.extra.Certificates || l.docs.some((d) => d.kind === "Certificate"),
      l.extra.Achievements,
      l.docs.some((d) => d.kind === "Resume"),
    ].filter(Boolean).length *
      100) /
      11,
  );
}
