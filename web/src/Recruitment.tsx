import { API_ORIGIN } from "./apiOrigin";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  Building2,
  Check,
  Copy,
  ExternalLink,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  Users,
  X,
} from "lucide-react";
import {
  ApplicationPreview,
  ApplicationStatus,
  EmploymentType,
  Empty,
  ExperienceLevel,
  JobRequisition,
  JobRequisitionList,
  JobStatus,
  MyApplicationList,
  NextApplicationStage,
  ORG_TAGLINE,
  Panel,
  PublicCareersBoard,
  PublicJob,
  PublicJobDetail,
  StaffApplication,
  StaffApplicationList,
  errorText,
  isStaffRole,
  useSpace,
} from "./shared";
import { OlderBackendNotice } from "./Organization";
import OfferPanel from "./OfferPanel";
import { InterviewSchedule, StaffInterviews } from "./JobInterviews";

const API_BASE = API_ORIGIN;
const JOBS_PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 250;

export const APPLICATION_STATUS_LABELS: Record<ApplicationStatus, string> = {
  applied: "Applied",
  screening: "Screening",
  shortlist_review: "Shortlist review",
};

const FIELD_LABELS: Record<string, string> = {
  full_name: "Full name",
  email: "Email address",
  skills: "Skills",
  experience_years: "Years of experience",
  education: "Education",
  location: "Location",
  cover_note: "Application note",
  phone_number: "Phone number",
  bio: "Bio / summary",
  resume_path: "Resume file",
  resume_text: "Resume text",
  github_url: "GitHub URL",
  linkedin_url: "LinkedIn URL",
  portfolio_url: "Portfolio URL",
  overall_score: "AI score",
  interviews: "Mock interviews",
};

function appStatusBadgeClass(status: ApplicationStatus): string {
  if (status === "shortlist_review") return "org-badge ok";
  if (status === "screening") return "org-badge warn";
  return "org-badge";
}

function errorStatus(e: unknown): number {
  return e && typeof e === "object" && "status" in e
    ? Number((e as { status: unknown }).status)
    : 0;
}

function PaginationBar({
  label,
  page,
  pageSize,
  total,
  disabled,
  onPageChange,
}: {
  label: string;
  page: number;
  pageSize: number;
  total: number;
  disabled?: boolean;
  onPageChange: (nextPage: number) => void;
}) {
  if (total <= 0) return null;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(0, page), totalPages - 1);
  const start = safePage * pageSize + 1;
  const end = Math.min(total, (safePage + 1) * pageSize);

  return (
    <nav className="rec-pagination" aria-label={label}>
      <span>
        Showing {start}–{end} of {total}
      </span>
      {totalPages > 1 && (
        <div className="rec-pagination-controls">
          <button
            type="button"
            className="chips-btn"
            disabled={disabled || safePage <= 0}
            onClick={() => onPageChange(safePage - 1)}
          >
            Previous
          </button>
          <span>
            Page {safePage + 1} of {totalPages}
          </span>
          <button
            type="button"
            className="chips-btn"
            disabled={disabled || safePage >= totalPages - 1}
            onClick={() => onPageChange(safePage + 1)}
          >
            Next
          </button>
        </div>
      )}
    </nav>
  );
}

export const STATUS_LABELS: Record<JobStatus, string> = {
  draft: "Draft",
  pending_approval: "Pending approval",
  changes_requested: "Changes requested",
  approved: "Approved",
  published: "Published",
  closed: "Closed",
};

const EMPLOYMENT_LABELS: Record<EmploymentType, string> = {
  full_time: "Full-time",
  part_time: "Part-time",
  contract: "Contract",
  internship: "Internship",
  temporary: "Temporary",
};

const EXPERIENCE_LABELS: Record<ExperienceLevel, string> = {
  entry: "Entry level",
  mid: "Mid level",
  senior: "Senior",
  lead: "Lead",
  executive: "Executive",
};

function statusBadgeClass(status: JobStatus): string {
  if (status === "published") return "org-badge ok";
  if (status === "pending_approval" || status === "changes_requested") return "org-badge warn";
  if (status === "closed") return "org-badge muted";
  return "org-badge";
}

function fmtDate(iso?: string | null) {
  if (!iso) return "—";
  const parsed = Date.parse(iso.endsWith("Z") ? iso : iso + "Z");
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function fmtExperience(
  level: ExperienceLevel,
  minYears?: number | null,
  maxYears?: number | null,
): string {
  const base = EXPERIENCE_LABELS[level] || level;
  if (minYears != null && maxYears != null) return `${base} (${minYears}–${maxYears} yrs)`;
  if (minYears != null) return `${base} (${minYears}+ yrs)`;
  if (maxYears != null) return `${base} (up to ${maxYears} yrs)`;
  return base;
}

function fmtSalary(
  min?: number | null,
  max?: number | null,
  currency?: string | null,
): string | null {
  if (!currency || (min == null && max == null)) return null;
  const fmt = (n: number) => {
    try {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency,
        maximumFractionDigits: 0,
      }).format(n);
    } catch {
      return `${currency} ${n.toLocaleString()}`;
    }
  };
  if (min != null && max != null) return `${fmt(min)} – ${fmt(max)}`;
  if (min != null) return `From ${fmt(min)}`;
  return `Up to ${fmt(max!)}`;
}

function buildCareersUrl(orgSlug: string, jobSlug?: string): string {
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const path = jobSlug ? `#careers/${orgSlug}/${jobSlug}` : `#careers/${orgSlug}`;
  return `${origin}/${path}`;
}

function ShareButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="chips-btn"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setCopied(true);
          setTimeout(() => setCopied(false), 1800);
        } catch {
          setCopied(false);
        }
      }}
    >
      {copied ? <Check /> : <Copy />}
      {copied ? "Copied" : label}
    </button>
  );
}

type FormState = {
  title: string;
  department: string;
  location: string;
  employment_type: EmploymentType;
  experience_level: ExperienceLevel;
  experience_min_years: string;
  experience_max_years: string;
  headcount: string;
  skills: string;
  salary_min: string;
  salary_max: string;
  salary_currency: string;
  description: string;
};

const EMPTY_FORM: FormState = {
  title: "",
  department: "",
  location: "",
  employment_type: "full_time",
  experience_level: "mid",
  experience_min_years: "",
  experience_max_years: "",
  headcount: "1",
  skills: "",
  salary_min: "",
  salary_max: "",
  salary_currency: "",
  description: "",
};

function jobToForm(job: JobRequisition): FormState {
  return {
    title: job.title,
    department: job.department || "",
    location: job.location,
    employment_type: job.employment_type,
    experience_level: job.experience_level,
    experience_min_years: job.experience_min_years != null ? String(job.experience_min_years) : "",
    experience_max_years: job.experience_max_years != null ? String(job.experience_max_years) : "",
    headcount: String(job.headcount),
    skills: job.skills.join(", "),
    salary_min: job.salary_min != null ? String(job.salary_min) : "",
    salary_max: job.salary_max != null ? String(job.salary_max) : "",
    salary_currency: job.salary_currency || "",
    description: job.description,
  };
}

function parseOptionalInt(raw: string, label: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < 0) {
    throw new Error(`${label} must be a whole non-negative number.`);
  }
  return num;
}

export function RecruitmentPage() {
  const { activeOrg, orgsSupported, orgsLoading, go } = useSpace();

  if (!orgsSupported) {
    return (
      <div className="rec-page">
        <h1>Recruitment</h1>
        <OlderBackendNotice />
      </div>
    );
  }
  if (orgsLoading && !activeOrg) {
    return (
      <div className="rec-page">
        <h1>Recruitment</h1>
        <Panel title="Loading organization…">
          <p>Preparing your tenant recruitment workspace.</p>
        </Panel>
      </div>
    );
  }
  if (!activeOrg) {
    return (
      <div className="rec-page">
        <h1>Recruitment</h1>
        <Panel title="Organization required">
          <p>
            Create or join an organization to draft job requisitions, run approval
            workflows, and publish a public careers board.
          </p>
          <button type="button" className="solid" onClick={() => go("Organization")}>
            <Building2 /> Go to Organization
          </button>
        </Panel>
      </div>
    );
  }

  if (!isStaffRole(activeOrg.role)) {
    const publicUrl = buildCareersUrl(activeOrg.slug);
    return (
      <div className="rec-page">
        <h1>Recruitment</h1>
        <p className="rec-sub">
          Public openings for <strong>{activeOrg.name}</strong>.
        </p>
        <Panel title="Staff access required">
          <p>
            Internal requisition drafts, compensation ranges, and approval controls
            are restricted to organization owners, admins, and HR members. You can
            browse published openings on the public careers board.
          </p>
          <div className="line rec-actions-left">
            <a className="solid rec-link-btn" href={`#careers/${activeOrg.slug}`}>
              <ExternalLink /> View public careers board
            </a>
            <ShareButton value={publicUrl} label="Copy board link" />
          </div>
        </Panel>
      </div>
    );
  }

  return <RecruitmentContent key={activeOrg.id} />;
}

function RecruitmentContent() {
  const { activeOrg, api, refreshOrgs } = useSpace();
  const org = activeOrg!;
  const canReview = org.role === "owner" || org.role === "admin";

  const [tab, setTab] = useState<"requisitions" | "applications">("requisitions");
  const [data, setData] = useState<JobRequisitionList | null>(null);
  const [loading, setLoading] = useState(true);
  const [authLost, setAuthLost] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyId, setBusyId] = useState("");

  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [page, setPage] = useState(0);

  const [editorOpen, setEditorOpen] = useState(false);
  const [editingJob, setEditingJob] = useState<JobRequisition | null>(null);
  const [editorConflict, setEditorConflict] = useState("");
  const [reloadingEdit, setReloadingEdit] = useState(false);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);

  const [returnTarget, setReturnTarget] = useState<{ id: string; revision: number } | null>(null);
  const [returnNote, setReturnNote] = useState("");

  const mountedRef = useRef(true);
  const orgIdRef = useRef(org.id);
  const reqSeqRef = useRef(0);
  const authLostRef = useRef(false);
  const returnTargetRef = useRef<{ id: string; revision: number } | null>(null);

  const setReturnState = useCallback(
    (next: { id: string; revision: number } | null, note = "") => {
      returnTargetRef.current = next;
      setReturnTarget(next);
      setReturnNote(note);
    },
    [],
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      reqSeqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    const trimmed = searchText.trim();
    if (trimmed === debouncedSearch) return;
    const timer = setTimeout(() => {
      setDebouncedSearch(trimmed);
      setPage(0);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText, debouncedSearch]);

  const handleAuthFailure = useCallback(
    (err: unknown) => {
      if (authLostRef.current) return;
      authLostRef.current = true;
      reqSeqRef.current += 1;
      setLoading(false);
      setBusyId("");
      setSaving(false);
      setReloadingEdit(false);
      setData(null);
      setAuthLost(true);
      setEditorOpen(false);
      setEditingJob(null);
      setEditorConflict("");
      setForm(EMPTY_FORM);
      setReturnState(null);
      setNotice("");
      setError(errorText(err));
      void refreshOrgs();
    },
    [refreshOrgs, setReturnState],
  );

  const loadJobs = useCallback(
    async (opts?: { preserveError?: boolean }) => {
      if (authLostRef.current) return;
      const seq = ++reqSeqRef.current;
      const requestedOrgId = org.id;
      setLoading(true);
      if (!opts?.preserveError) setError("");
      try {
        const params = new URLSearchParams();
        if (statusFilter) params.set("status", statusFilter);
        if (typeFilter) params.set("employment_type", typeFilter);
        if (debouncedSearch) params.set("q", debouncedSearch);
        params.set("skip", String(page * JOBS_PAGE_SIZE));
        params.set("limit", String(JOBS_PAGE_SIZE));
        const qs = params.toString();
        const result = (await api(
          `/organizations/${requestedOrgId}/jobs?${qs}`,
        )) as JobRequisitionList;
        if (
          !mountedRef.current ||
          authLostRef.current ||
          seq !== reqSeqRef.current ||
          orgIdRef.current !== requestedOrgId
        ) {
          return;
        }
        const activeReturn = returnTargetRef.current;
        if (activeReturn) {
          const refreshed = result.items.find((item) => item.id === activeReturn.id);
          if (
            !refreshed ||
            refreshed.revision !== activeReturn.revision ||
            refreshed.status !== "pending_approval"
          ) {
            setReturnState(null);
            if (
              !opts?.preserveError &&
              refreshed &&
              refreshed.revision !== activeReturn.revision
            ) {
              const staleMsg = `"${refreshed.title}" updated to rev ${refreshed.revision}; closed stale feedback form.`;
              setNotice((prev) => (prev ? `${prev} ${staleMsg}` : staleMsg));
            }
          }
        }
        if (result.total > 0 && result.items.length === 0 && page > 0) {
          setPage(Math.max(0, Math.ceil(result.total / JOBS_PAGE_SIZE) - 1));
          return;
        }
        setData(result);
      } catch (e) {
        if (
          !mountedRef.current ||
          authLostRef.current ||
          seq !== reqSeqRef.current ||
          orgIdRef.current !== requestedOrgId
        ) {
          return;
        }
        const status = errorStatus(e);
        if (status === 403 || status === 404) {
          handleAuthFailure(e);
          return;
        }
        setError(errorText(e));
      } finally {
        if (
          mountedRef.current &&
          !authLostRef.current &&
          seq === reqSeqRef.current &&
          orgIdRef.current === requestedOrgId
        ) {
          setLoading(false);
        }
      }
    },
    [
      api,
      debouncedSearch,
      handleAuthFailure,
      org.id,
      page,
      setReturnState,
      statusFilter,
      typeFilter,
    ],
  );

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  function openCreate() {
    setEditingJob(null);
    setEditorConflict("");
    setForm(EMPTY_FORM);
    setError("");
    setNotice("");
    setEditorOpen(true);
  }

  function openEdit(job: JobRequisition) {
    setEditingJob(job);
    setEditorConflict("");
    setForm(jobToForm(job));
    setError("");
    setNotice("");
    setEditorOpen(true);
  }

  async function reloadEditingJob() {
    if (!editingJob || authLostRef.current) return;
    const requestedOrgId = org.id;
    setReloadingEdit(true);
    setError("");
    setNotice("");
    try {
      const fresh = (await api(
        `/organizations/${requestedOrgId}/jobs/${editingJob.id}`,
      )) as JobRequisition;
      if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
      if (fresh.status === "draft" || fresh.status === "changes_requested") {
        setEditingJob(fresh);
        setForm(jobToForm(fresh));
        setEditorConflict("");
        setNotice(`Loaded revision ${fresh.revision} of "${fresh.title}". Review before saving.`);
      } else {
        setEditorOpen(false);
        setEditingJob(null);
        setEditorConflict("");
        setForm(EMPTY_FORM);
        setError(
          `This requisition is now "${STATUS_LABELS[fresh.status]}" (rev ${fresh.revision}) and can no longer be edited.`,
        );
        await loadJobs({ preserveError: true });
      }
    } catch (err) {
      if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
      const status = errorStatus(err);
      if (status === 403 || status === 404) {
        handleAuthFailure(err);
        return;
      }
      setError(errorText(err));
      setEditorConflict(errorText(err));
    } finally {
      if (mountedRef.current && !authLostRef.current && orgIdRef.current === requestedOrgId) {
        setReloadingEdit(false);
      }
    }
  }

  async function saveJob(e: FormEvent) {
    e.preventDefault();
    if (authLostRef.current) return;
    setError("");
    setNotice("");
    const requestedOrgId = org.id;
    let payload: Record<string, unknown>;
    try {
      const headcount = parseOptionalInt(form.headcount, "Headcount");
      if (headcount === null || headcount < 1 || headcount > 500) {
        throw new Error("Headcount must be a whole number between 1 and 500.");
      }
      const expMin = parseOptionalInt(form.experience_min_years, "Minimum experience");
      const expMax = parseOptionalInt(form.experience_max_years, "Maximum experience");
      if (expMin !== null && expMax !== null && expMax < expMin) {
        throw new Error("Maximum experience must be greater than or equal to minimum experience.");
      }
      const salMin = parseOptionalInt(form.salary_min, "Minimum salary");
      const salMax = parseOptionalInt(form.salary_max, "Maximum salary");
      const currency = form.salary_currency.trim().toUpperCase();
      if (salMin !== null && salMax !== null && salMax < salMin) {
        throw new Error("Maximum salary must be greater than or equal to minimum salary.");
      }
      if ((salMin !== null || salMax !== null) && !/^[A-Z]{3}$/.test(currency)) {
        throw new Error("Provide a 3-letter ISO currency code (e.g., USD, INR, EUR) with the salary range.");
      }
      if (salMin === null && salMax === null && currency) {
        throw new Error("Enter a minimum or maximum salary when specifying a currency.");
      }
      const skills = form.skills
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      payload = {
        title: form.title.trim(),
        department: form.department.trim() || null,
        location: form.location.trim(),
        employment_type: form.employment_type,
        experience_level: form.experience_level,
        experience_min_years: expMin,
        experience_max_years: expMax,
        headcount,
        skills,
        salary_min: salMin,
        salary_max: salMax,
        salary_currency: currency || null,
        description: form.description.trim(),
      };
    } catch (validationErr) {
      setError(errorText(validationErr));
      return;
    }

    setSaving(true);
    try {
      if (editingJob) {
        await api(
          `/organizations/${requestedOrgId}/jobs/${editingJob.id}`,
          { ...payload, expected_revision: editingJob.revision },
          "PATCH",
        );
        if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
        setNotice(`Updated draft "${payload.title as string}".`);
      } else {
        await api(`/organizations/${requestedOrgId}/jobs`, payload, "POST");
        if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
        setNotice(`Created draft requisition "${payload.title as string}".`);
      }
      setEditorOpen(false);
      setEditingJob(null);
      setEditorConflict("");
      setForm(EMPTY_FORM);
      await loadJobs();
    } catch (err) {
      if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
      const status = errorStatus(err);
      if (status === 403 || status === 404) {
        handleAuthFailure(err);
        return;
      }
      const msg = errorText(err);
      setError(msg);
      if (status === 409 && editingJob) {
        setEditorConflict(msg);
        void loadJobs({ preserveError: true });
      }
    } finally {
      if (mountedRef.current && !authLostRef.current && orgIdRef.current === requestedOrgId) {
        setSaving(false);
      }
    }
  }

  async function runAction(
    job: JobRequisition,
    action: "submit" | "approve" | "request-changes" | "publish" | "close",
    body?: Record<string, unknown>,
    expectedRevision: number = job.revision,
  ) {
    if (authLostRef.current) return;
    const requestedOrgId = org.id;
    setBusyId(job.id);
    setError("");
    setNotice("");
    try {
      await api(
        `/organizations/${requestedOrgId}/jobs/${job.id}/${action}`,
        { ...(body || {}), expected_revision: expectedRevision },
        "POST",
      );
      if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
      const labels: Record<typeof action, string> = {
        submit: `Submitted "${job.title}" for approval.`,
        approve: `Approved "${job.title}". Ready for explicit publication.`,
        "request-changes": `Returned "${job.title}" for edits.`,
        publish: `Published "${job.title}" to the public careers board.`,
        close: `Closed "${job.title}" and removed it from the public careers board.`,
      };
      setNotice(labels[action]);
      if (action === "request-changes") {
        setReturnState(null);
      }
      await loadJobs();
    } catch (err) {
      if (!mountedRef.current || authLostRef.current || orgIdRef.current !== requestedOrgId) return;
      const status = errorStatus(err);
      if (status === 403 || status === 404) {
        handleAuthFailure(err);
        return;
      }
      setError(errorText(err));
      if (status === 409) {
        void loadJobs({ preserveError: true });
      }
    } finally {
      if (mountedRef.current && !authLostRef.current && orgIdRef.current === requestedOrgId) {
        setBusyId("");
      }
    }
  }

  const counts = data?.status_counts || {
    draft: 0,
    pending_approval: 0,
    changes_requested: 0,
    approved: 0,
    published: 0,
    closed: 0,
  };
  const boardUrl = buildCareersUrl(data?.organization_slug || org.slug);
  const jobs = data?.items || [];

  if (authLost) {
    return (
      <div className="rec-page">
        <h1>Recruitment</h1>
        <Panel title="Access unavailable">
          <p className="error" role="alert">
            {error || "Your access to internal requisitions is no longer available."}
          </p>
          <p>
            Cached requisition data has been cleared and your organization membership is
            being refreshed.
          </p>
        </Panel>
      </div>
    );
  }

  const tabBar = (
    <div className="org-tabs" role="tablist" aria-label="Recruitment views">
      <button
        type="button"
        role="tab"
        aria-selected={tab === "requisitions"}
        className={tab === "requisitions" ? "solid" : "chips-btn"}
        onClick={() => setTab("requisitions")}
      >
        Requisitions
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={tab === "applications"}
        className={tab === "applications" ? "solid" : "chips-btn"}
        onClick={() => setTab("applications")}
      >
        Applications
      </button>
    </div>
  );

  if (tab === "applications") {
    return (
      <div className="rec-page">
        <div className="row">
          <div>
            <h1>Recruitment</h1>
            <p className="rec-sub">
              Candidate applications &amp; human review queue for <strong>{org.name}</strong>.
            </p>
          </div>
        </div>
        {tabBar}
        <StaffApplicationsPanel key={org.id} />
      </div>
    );
  }

  return (
    <div className="rec-page">
      <div className="row">
        <div>
          <h1>Recruitment</h1>
          <p className="rec-sub">
            Job requisitions &amp; approval workflow for <strong>{org.name}</strong>.
          </p>
        </div>
        <button type="button" className="solid" onClick={openCreate}>
          <Plus /> New requisition
        </button>
      </div>

      {tabBar}

      <section className="org-stats" aria-label="Requisition status counts">
        <div className="box">
          <small>Draft</small>
          <strong>{counts.draft}</strong>
        </div>
        <div className="box">
          <small>Pending approval</small>
          <strong>{counts.pending_approval}</strong>
        </div>
        <div className="box">
          <small>Changes requested</small>
          <strong>{counts.changes_requested}</strong>
        </div>
        <div className="box">
          <small>Approved</small>
          <strong>{counts.approved}</strong>
        </div>
        <div className="box">
          <small>Published</small>
          <strong>{counts.published}</strong>
        </div>
        <div className="box">
          <small>Closed</small>
          <strong>{counts.closed}</strong>
        </div>
      </section>

      <Panel
        title="Public careers board"
        action={
          <div className="line">
            <ShareButton value={boardUrl} label="Copy board URL" />
            <a className="chips-btn rec-link-btn" href={`#careers/${org.slug}`}>
              <ExternalLink /> Open board
            </a>
          </div>
        }
      >
        <p className="rec-tight">
          Only explicitly <strong>approved</strong> and then <strong>published</strong>{" "}
          openings appear publicly. Drafts, pending reviews, review notes, and closed roles
          remain private.
        </p>
        <div className="org-copy-row">
          <input aria-label="Public careers board URL" readOnly value={boardUrl} />
        </div>
      </Panel>

      {error && (
        <p className="error rec-alert" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="org-success rec-alert" role="status">
          {notice}
        </p>
      )}

      {editorOpen && (
        <Panel
          title={editingJob ? `Edit requisition: ${editingJob.title}` : "Create draft requisition"}
          action={
            <button
              type="button"
              className="chips-btn"
              onClick={() => {
                setEditorOpen(false);
                setEditingJob(null);
                setEditorConflict("");
              }}
            >
              <X /> Cancel
            </button>
          }
        >
          <form className="rec-form" onSubmit={saveJob}>
            {editingJob && (
              <p className="rec-editor-sub">
                Editing revision <strong>{editingJob.revision}</strong> ({STATUS_LABELS[editingJob.status]}).
              </p>
            )}
            {editorConflict && editingJob && (
              <div className="rec-conflict-banner" role="alert">
                <span>
                  {editorConflict} Your unsaved edits are still in the form.
                </span>
                <div className="line">
                  <button
                    type="button"
                    className="chips-btn"
                    disabled={reloadingEdit}
                    onClick={() => void reloadEditingJob()}
                  >
                    <RefreshCw /> {reloadingEdit ? "Loading…" : "Load latest version"}
                  </button>
                </div>
              </div>
            )}
            <div className="rec-form-grid">
              <label>
                Job title *
                <input
                  name="title"
                  required
                  minLength={3}
                  maxLength={160}
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                  placeholder="e.g. Senior Backend Engineer"
                />
              </label>
              <label>
                Department
                <input
                  name="department"
                  maxLength={100}
                  value={form.department}
                  onChange={(e) => setForm({ ...form, department: e.target.value })}
                  placeholder="e.g. Engineering"
                />
              </label>
              <label>
                Location *
                <input
                  name="location"
                  required
                  minLength={2}
                  maxLength={160}
                  value={form.location}
                  onChange={(e) => setForm({ ...form, location: e.target.value })}
                  placeholder="e.g. Remote, or Hybrid — Bengaluru"
                />
              </label>
              <label>
                Headcount *
                <input
                  name="headcount"
                  type="number"
                  required
                  min={1}
                  max={500}
                  step={1}
                  value={form.headcount}
                  onChange={(e) => setForm({ ...form, headcount: e.target.value })}
                />
              </label>
              <label>
                Employment type *
                <select
                  name="employment_type"
                  value={form.employment_type}
                  onChange={(e) =>
                    setForm({ ...form, employment_type: e.target.value as EmploymentType })
                  }
                >
                  {Object.entries(EMPLOYMENT_LABELS).map(([val, label]) => (
                    <option key={val} value={val}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Experience level *
                <select
                  name="experience_level"
                  value={form.experience_level}
                  onChange={(e) =>
                    setForm({ ...form, experience_level: e.target.value as ExperienceLevel })
                  }
                >
                  {Object.entries(EXPERIENCE_LABELS).map(([val, label]) => (
                    <option key={val} value={val}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Min experience (years)
                <input
                  name="experience_min_years"
                  type="number"
                  min={0}
                  max={60}
                  step={1}
                  value={form.experience_min_years}
                  onChange={(e) => setForm({ ...form, experience_min_years: e.target.value })}
                  placeholder="Optional"
                />
              </label>
              <label>
                Max experience (years)
                <input
                  name="experience_max_years"
                  type="number"
                  min={0}
                  max={60}
                  step={1}
                  value={form.experience_max_years}
                  onChange={(e) => setForm({ ...form, experience_max_years: e.target.value })}
                  placeholder="Optional"
                />
              </label>
              <label>
                Salary min (optional)
                <input
                  name="salary_min"
                  type="number"
                  min={0}
                  max={100000000}
                  step={1}
                  value={form.salary_min}
                  onChange={(e) => setForm({ ...form, salary_min: e.target.value })}
                  placeholder="e.g. 120000"
                />
              </label>
              <label>
                Salary max (optional)
                <input
                  name="salary_max"
                  type="number"
                  min={0}
                  max={100000000}
                  step={1}
                  value={form.salary_max}
                  onChange={(e) => setForm({ ...form, salary_max: e.target.value })}
                  placeholder="e.g. 160000"
                />
              </label>
              <label>
                Currency (ISO-3)
                <input
                  name="salary_currency"
                  maxLength={3}
                  value={form.salary_currency}
                  onChange={(e) =>
                    setForm({ ...form, salary_currency: e.target.value.toUpperCase() })
                  }
                  placeholder="USD, INR, EUR"
                />
              </label>
              <label className="rec-span-2">
                Skills (comma-separated, up to 30)
                <input
                  name="skills"
                  value={form.skills}
                  onChange={(e) => setForm({ ...form, skills: e.target.value })}
                  placeholder="Python, FastAPI, PostgreSQL"
                />
              </label>
              <label className="rec-span-full">
                Role description * (at least 20 characters)
                <textarea
                  name="description"
                  rows={5}
                  required
                  minLength={20}
                  maxLength={10000}
                  value={form.description}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                  placeholder="Outline responsibilities, qualifications, and team context."
                />
              </label>
            </div>
            <div className="line rec-actions-left">
              <button type="submit" className="solid" disabled={saving}>
                {saving ? "Saving…" : editingJob ? "Save changes" : "Save as draft"}
              </button>
              <button
                type="button"
                className="chips-btn"
                onClick={() => {
                  setEditorOpen(false);
                  setEditingJob(null);
                  setEditorConflict("");
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        </Panel>
      )}

      <Panel
        title="Job requisitions"
        action={
          <button type="button" className="chips-btn" onClick={() => void loadJobs()} disabled={loading}>
            <RefreshCw /> Refresh
          </button>
        }
      >
        <div className="rec-filters">
          <div className="org-search-input">
            <Search />
            <input
              aria-label="Search requisitions"
              placeholder="Search title, location, department…"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
            />
          </div>
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABELS).map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by employment type"
            value={typeFilter}
            onChange={(e) => {
              setTypeFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="">All types</option>
            {Object.entries(EMPLOYMENT_LABELS).map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>

        {loading && data && (
          <p className="rec-updating" role="status">
            Updating requisitions…
          </p>
        )}

        {loading && !data ? (
          <p>Loading job requisitions…</p>
        ) : !data && error ? (
          <Empty>
            <h3>Unable to load job requisitions</h3>
            <p>{error}</p>
            <button type="button" className="chips-btn" onClick={() => void loadJobs()}>
              <RefreshCw /> Try again
            </button>
          </Empty>
        ) : jobs.length === 0 ? (
          <Empty>
            <h3>No job requisitions found</h3>
            <p>Create a draft requisition to start the approval and publishing workflow.</p>
            <button type="button" className="solid" onClick={openCreate}>
              <Plus /> Create requisition
            </button>
          </Empty>
        ) : (
          <div className="rec-list" aria-busy={loading}>
            {jobs.map((job) => {
              const salary = fmtSalary(job.salary_min, job.salary_max, job.salary_currency);
              const shareUrl =
                job.status === "published" ? buildCareersUrl(org.slug, job.slug) : "";
              const isBusy = busyId === job.id;
              const isEditable = job.status === "draft" || job.status === "changes_requested";
              return (
                <article key={job.id} className="rec-card" aria-label={job.title}>
                  <div className="row">
                    <div>
                      <h3>{job.title}</h3>
                      <div className="rec-meta">
                        {job.department && <span>{job.department}</span>}
                        <span>
                          <MapPin /> {job.location}
                        </span>
                        <span>{EMPLOYMENT_LABELS[job.employment_type]}</span>
                        <span>
                          {fmtExperience(
                            job.experience_level,
                            job.experience_min_years,
                            job.experience_max_years,
                          )}
                        </span>
                        <span>
                          <Users /> {job.headcount} opening{job.headcount === 1 ? "" : "s"}
                        </span>
                        {salary && <span>{salary}</span>}
                      </div>
                    </div>
                    <span className={statusBadgeClass(job.status)}>
                      {STATUS_LABELS[job.status]}
                    </span>
                  </div>

                  {job.skills.length > 0 && (
                    <div className="rec-skills">
                      {job.skills.map((skill) => (
                        <span key={skill} className="rec-skill-chip">
                          {skill}
                        </span>
                      ))}
                    </div>
                  )}

                  <p className="rec-desc">{job.description}</p>

                  {job.review_notes && (
                    <div className="rec-note" role="note">
                      <strong>Internal review note:</strong> {job.review_notes}
                    </div>
                  )}

                  <div className="rec-foot">
                    <small>
                      Rev {job.revision} · Created {fmtDate(job.created_at)}
                      {job.created_by_name ? ` by ${job.created_by_name}` : ""}
                      {job.published_at ? ` · Published ${fmtDate(job.published_at)}` : ""}
                      {job.closed_at ? ` · Closed ${fmtDate(job.closed_at)}` : ""}
                    </small>

                    <div className="line rec-actions-left">
                      {isEditable && (
                        <>
                          <button
                            type="button"
                            className="chips-btn"
                            disabled={isBusy}
                            onClick={() => openEdit(job)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="solid"
                            disabled={isBusy}
                            onClick={() => void runAction(job, "submit")}
                          >
                            {isBusy ? "Working…" : "Submit for approval"}
                          </button>
                        </>
                      )}

                      {job.status === "pending_approval" &&
                        (canReview ? (
                          <>
                            <button
                              type="button"
                              className="solid"
                              disabled={isBusy}
                              onClick={() => void runAction(job, "approve")}
                            >
                              {isBusy ? "Working…" : "Approve"}
                            </button>
                            <button
                              type="button"
                              className="chips-btn"
                              disabled={isBusy}
                              onClick={() => {
                                const isSame =
                                  returnTarget?.id === job.id &&
                                  returnTarget.revision === job.revision;
                                setReturnState(
                                  isSame ? null : { id: job.id, revision: job.revision },
                                );
                              }}
                            >
                              Return for edits
                            </button>
                          </>
                        ) : (
                          <small className="rec-wait">Awaiting owner or admin review</small>
                        ))}

                      {job.status === "approved" &&
                        (canReview ? (
                          <>
                            <button
                              type="button"
                              className="solid"
                              disabled={isBusy}
                              onClick={() => void runAction(job, "publish")}
                            >
                              {isBusy ? "Working…" : "Publish opening"}
                            </button>
                            <button
                              type="button"
                              className="chips-btn"
                              disabled={isBusy}
                              onClick={() => void runAction(job, "close")}
                            >
                              Close
                            </button>
                          </>
                        ) : (
                          <small className="rec-wait">Approved — awaiting owner or admin publish</small>
                        ))}

                      {job.status === "published" && (
                        <>
                          <ShareButton value={shareUrl} label="Copy share link" />
                          <a className="chips-btn rec-link-btn" href={`#careers/${org.slug}/${job.slug}`}>
                            <ExternalLink /> View live
                          </a>
                          {canReview && (
                            <button
                              type="button"
                              className="chips-btn"
                              disabled={isBusy}
                              onClick={() => void runAction(job, "close")}
                            >
                              {isBusy ? "Working…" : "Close opening"}
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>

                  {returnTarget?.id === job.id &&
                    returnTarget.revision === job.revision &&
                    canReview && (
                    <form
                      className="rec-return-form"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (
                          !returnTarget ||
                          returnTarget.id !== job.id ||
                          returnTarget.revision !== job.revision
                        ) {
                          setReturnState(null);
                          setError(
                            "This requisition changed since you opened the feedback form. Review the latest revision before returning it for edits.",
                          );
                          return;
                        }
                        if (returnNote.trim().length < 3) {
                          setError("Provide at least 3 characters of feedback before returning for edits.");
                          return;
                        }
                        void runAction(
                          job,
                          "request-changes",
                          { note: returnNote.trim() },
                          returnTarget.revision,
                        );
                      }}
                    >
                      <label>
                        Feedback for edits (internal only)
                        <input
                          required
                          minLength={3}
                          maxLength={1000}
                          value={returnNote}
                          onChange={(e) => setReturnNote(e.target.value)}
                          placeholder="Describe what needs to be updated before approval."
                        />
                      </label>
                      <div className="line rec-actions-left">
                        <button type="submit" className="solid" disabled={isBusy}>
                          Send back for edits
                        </button>
                        <button
                          type="button"
                          className="chips-btn"
                          onClick={() => {
                            setReturnState(null);
                          }}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                </article>
              );
            })}
          </div>
        )}
        {data && (
          <PaginationBar
            label="Requisitions pagination"
            page={page}
            pageSize={JOBS_PAGE_SIZE}
            total={data.total}
            disabled={loading}
            onPageChange={(nextPage) => setPage(nextPage)}
          />
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Public Read-Only Careers Board & Job Detail (Works Logged Out or Signed In)
// ---------------------------------------------------------------------------

export function PublicCareersPage(props: {
  orgSlug: string;
  jobSlug?: string;
  signedIn: boolean;
  token?: string;
  userId?: string;
  profileReady?: boolean;
  onRequestAuth?: (orgSlug: string, jobSlug: string, mode: "login" | "register") => void;
  onRequestCompleteProfile?: (orgSlug: string, jobSlug: string) => void;
  onOpenMyApplications?: () => void;
  onSessionExpired?: () => void;
  onExit: () => void;
}) {
  return <PublicCareersBoardView key={`${props.orgSlug}:${props.userId || "anon"}`} {...props} />;
}

function PublicCareersBoardView({
  orgSlug,
  jobSlug,
  signedIn,
  token = "",
  userId = "",
  profileReady = false,
  onRequestAuth,
  onRequestCompleteProfile,
  onOpenMyApplications,
  onSessionExpired,
  onExit,
}: {
  orgSlug: string;
  jobSlug?: string;
  signedIn: boolean;
  token?: string;
  userId?: string;
  profileReady?: boolean;
  onRequestAuth?: (orgSlug: string, jobSlug: string, mode: "login" | "register") => void;
  onRequestCompleteProfile?: (orgSlug: string, jobSlug: string) => void;
  onOpenMyApplications?: () => void;
  onSessionExpired?: () => void;
  onExit: () => void;
}) {
  const [board, setBoard] = useState<PublicCareersBoard | null>(null);
  const [detail, setDetail] = useState<PublicJobDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState("");

  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const [department, setDepartment] = useState("");
  const [location, setLocation] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const [page, setPage] = useState(0);

  const reqSeqRef = useRef(0);

  useEffect(() => {
    const trimmed = q.trim();
    if (trimmed === debouncedQ) return;
    const timer = setTimeout(() => {
      setDebouncedQ(trimmed);
      setPage(0);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [q, debouncedQ]);

  useEffect(() => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setNotFound(false);
    setError("");
    if (jobSlug) {
      setBoard(null);
      setDetail(null);
      fetch(`${API_BASE}/api/v1/careers/${encodeURIComponent(orgSlug)}/jobs/${encodeURIComponent(jobSlug)}`)
        .then(async (res) => {
          if (seq !== reqSeqRef.current) return;
          if (res.status === 404) {
            setDetail(null);
            setNotFound(true);
            return;
          }
          if (!res.ok) {
            throw new Error(`Unable to load job opening (${res.status}).`);
          }
          const json = (await res.json()) as PublicJobDetail;
          if (seq !== reqSeqRef.current) return;
          setDetail(json);
        })
        .catch((err) => {
          if (seq !== reqSeqRef.current) return;
          setError(errorText(err));
        })
        .finally(() => {
          if (seq === reqSeqRef.current) setLoading(false);
        });
    } else {
      setDetail(null);
      const params = new URLSearchParams();
      if (debouncedQ) params.set("q", debouncedQ);
      if (department) params.set("department", department);
      if (location) params.set("location", location);
      if (employmentType) params.set("employment_type", employmentType);
      params.set("skip", String(page * JOBS_PAGE_SIZE));
      params.set("limit", String(JOBS_PAGE_SIZE));
      const qs = params.toString();
      fetch(`${API_BASE}/api/v1/careers/${encodeURIComponent(orgSlug)}?${qs}`)
        .then(async (res) => {
          if (seq !== reqSeqRef.current) return;
          if (res.status === 404) {
            setBoard(null);
            setNotFound(true);
            return;
          }
          if (!res.ok) {
            throw new Error(`Unable to load careers board (${res.status}).`);
          }
          const json = (await res.json()) as PublicCareersBoard;
          if (seq !== reqSeqRef.current) return;
          if (json.total > 0 && json.jobs.length === 0 && page > 0) {
            setPage(Math.max(0, Math.ceil(json.total / JOBS_PAGE_SIZE) - 1));
            return;
          }
          setBoard(json);
        })
        .catch((err) => {
          if (seq !== reqSeqRef.current) return;
          setError(errorText(err));
        })
        .finally(() => {
          if (seq === reqSeqRef.current) setLoading(false);
        });
    }
  }, [orgSlug, jobSlug, debouncedQ, department, location, employmentType, page]);

  function renderJobCard(job: PublicJob) {
    const salary = fmtSalary(job.salary_min, job.salary_max, job.salary_currency);
    return (
      <article key={job.slug} className="careers-job-card">
        <div className="row">
          <div>
            <h2>{job.title}</h2>
            <div className="rec-meta">
              {job.department && <span>{job.department}</span>}
              <span>
                <MapPin /> {job.location}
              </span>
              <span>{EMPLOYMENT_LABELS[job.employment_type]}</span>
              <span>
                {fmtExperience(
                  job.experience_level,
                  job.experience_min_years,
                  job.experience_max_years,
                )}
              </span>
              <span>
                <Users /> {job.headcount} opening{job.headcount === 1 ? "" : "s"}
              </span>
              {salary && <span>{salary}</span>}
            </div>
          </div>
          <a className="solid rec-link-btn" href={`#careers/${orgSlug}/${job.slug}`}>
            View role
          </a>
        </div>
        {job.skills.length > 0 && (
          <div className="rec-skills">
            {job.skills.map((skill) => (
              <span key={skill} className="rec-skill-chip">
                {skill}
              </span>
            ))}
          </div>
        )}
      </article>
    );
  }

  return (
    <div className="space careers-shell">
      <header className="careers-topbar">
        <button type="button" className="careers-brand" onClick={onExit}>
          <img src="/favicon.svg" alt="" />
          <span>Orgix</span>
          <small>CAREERS</small>
        </button>
        <button type="button" className="chips-btn" onClick={onExit}>
          {signedIn ? "Back to workspace" : "Sign in"}
        </button>
      </header>

      <div className="careers-main">
        {notFound ? (
          <section className="box">
            <h1>{jobSlug ? "Opening not available" : "Careers page not found"}</h1>
            <p>
              {jobSlug
                ? "This role may have been closed, unpublished, or the link may be incorrect."
                : "We could not find an active organization careers page for this link."}
            </p>
            <div className="line rec-actions-left">
              {jobSlug && (
                <a className="solid rec-link-btn" href={`#careers/${orgSlug}`}>
                  <ArrowLeft /> View all openings
                </a>
              )}
              <button type="button" className="chips-btn" onClick={onExit}>
                {signedIn ? "Return to workspace" : "Go to Orgix sign in"}
              </button>
            </div>
          </section>
        ) : jobSlug ? (
          loading && !detail ? (
            <section className="box">
              <p>Loading public careers page…</p>
            </section>
          ) : error && !detail ? (
            <section className="box">
              <h1>Unable to load careers page</h1>
              <p className="error" role="alert">
                {error}
              </p>
            </section>
          ) : detail ? (
            <>
              <div className="careers-back-row">
                <a className="link rec-link-btn" href={`#careers/${detail.organization.slug}`}>
                  <ArrowLeft /> All openings at {detail.organization.name}
                </a>
                <ShareButton
                  value={buildCareersUrl(detail.organization.slug, detail.job.slug)}
                  label="Copy link"
                />
              </div>
              <section className="box careers-detail">
                <span className="careers-eyebrow">
                  {detail.organization.name}
                  {detail.organization.industry ? ` · ${detail.organization.industry}` : ""}
                </span>
                <h1>{detail.job.title}</h1>
                <div className="rec-meta careers-meta-lg">
                  {detail.job.department && <span>{detail.job.department}</span>}
                  <span>
                    <MapPin /> {detail.job.location}
                  </span>
                  <span>{EMPLOYMENT_LABELS[detail.job.employment_type]}</span>
                  <span>
                    {fmtExperience(
                      detail.job.experience_level,
                      detail.job.experience_min_years,
                      detail.job.experience_max_years,
                    )}
                  </span>
                  <span>
                    <Users /> {detail.job.headcount} opening{detail.job.headcount === 1 ? "" : "s"}
                  </span>
                  {fmtSalary(
                    detail.job.salary_min,
                    detail.job.salary_max,
                    detail.job.salary_currency,
                  ) && (
                    <span>
                      {fmtSalary(
                        detail.job.salary_min,
                        detail.job.salary_max,
                        detail.job.salary_currency,
                      )}
                    </span>
                  )}
                </div>
                {detail.job.published_at && (
                  <small>Published {fmtDate(detail.job.published_at)}</small>
                )}

                {detail.job.skills.length > 0 && (
                  <div className="rec-skills careers-skills-lg">
                    {detail.job.skills.map((skill) => (
                      <span key={skill} className="rec-skill-chip">
                        {skill}
                      </span>
                    ))}
                  </div>
                )}

                <div className="careers-description">{detail.job.description}</div>

                {detail.applications_enabled ? (
                  <JobApplicationCard
                    key={`${detail.organization.slug}:${detail.job.slug}:${userId || "anon"}`}
                    orgSlug={detail.organization.slug}
                    orgName={detail.organization.name}
                    jobSlug={detail.job.slug}
                    jobTitle={detail.job.title}
                    signedIn={signedIn}
                    token={token}
                    profileReady={profileReady}
                    onRequestAuth={onRequestAuth}
                    onRequestCompleteProfile={onRequestCompleteProfile}
                    onOpenMyApplications={onOpenMyApplications}
                    onSessionExpired={onSessionExpired}
                  />
                ) : (
                  <div className="careers-readonly-notice" role="status">
                    <strong>Read-only opening:</strong> Online applications are not yet
                    enabled in this release of Orgix. Please save or share this link for
                    reference.
                  </div>
                )}
              </section>
            </>
          ) : null
        ) : loading && !board ? (
          <section className="box">
            <p>Loading public careers page…</p>
          </section>
        ) : error && !board ? (
          <section className="box">
            <h1>Unable to load careers page</h1>
            <p className="error" role="alert">
              {error}
            </p>
          </section>
        ) : board ? (
          <>
            <section className="box careers-hero">
              <span className="careers-eyebrow">
                PUBLIC CAREERS BOARD
                {board.organization.industry ? ` · ${board.organization.industry}` : ""}
              </span>
              <h1>Open roles at {board.organization.name}</h1>
              {board.organization.description && <p>{board.organization.description}</p>}
              <div className="careers-readonly-notice" role="status">
                {board.applications_enabled
                  ? "Browse published openings below. Sign in on any role to preview the limited fields you will share and submit an application."
                  : "Read-only board showing published openings only. Online applications are planned for a future release."}
              </div>
            </section>

            <section className="box">
              <div className="rec-filters">
                <div className="org-search-input">
                  <Search />
                  <input
                    aria-label="Search open roles"
                    placeholder="Search title, location, department…"
                    value={q}
                    onChange={(e) => setQ(e.target.value)}
                  />
                </div>
                {board.departments.length > 0 && (
                  <select
                    aria-label="Filter by department"
                    value={department}
                    onChange={(e) => {
                      setDepartment(e.target.value);
                      setPage(0);
                    }}
                  >
                    <option value="">All departments</option>
                    {board.departments.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                )}
                {board.locations.length > 0 && (
                  <select
                    aria-label="Filter by location"
                    value={location}
                    onChange={(e) => {
                      setLocation(e.target.value);
                      setPage(0);
                    }}
                  >
                    <option value="">All locations</option>
                    {board.locations.map((loc) => (
                      <option key={loc} value={loc}>
                        {loc}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  aria-label="Filter by employment type"
                  value={employmentType}
                  onChange={(e) => {
                    setEmploymentType(e.target.value);
                    setPage(0);
                  }}
                >
                  <option value="">All types</option>
                  {Object.entries(EMPLOYMENT_LABELS).map(([val, label]) => (
                    <option key={val} value={val}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>

              {error && (
                <p className="error rec-alert" role="alert">
                  {error}
                </p>
              )}
              {loading && (
                <p className="rec-updating" role="status">
                  Updating openings…
                </p>
              )}

              {board.jobs.length === 0 ? (
                <Empty>
                  <h3>No published openings right now</h3>
                  <p>Check back later or clear your filters to see all available roles.</p>
                </Empty>
              ) : (
                <div className="rec-list" aria-busy={loading}>
                  {board.jobs.map(renderJobCard)}
                </div>
              )}

              <PaginationBar
                label="Openings pagination"
                page={page}
                pageSize={JOBS_PAGE_SIZE}
                total={board.total}
                disabled={loading}
                onPageChange={(nextPage) => setPage(nextPage)}
              />
            </section>
          </>
        ) : null}
      </div>

      <footer className="careers-footer">
        <span>ORGIX · {ORG_TAGLINE.toUpperCase()}</span>
      </footer>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Authenticated Application Preview / Consent Card (on Public Job Detail)
// ---------------------------------------------------------------------------

function formatApiErrorMessage(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const msgs = detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : "",
        )
        .filter(Boolean);
      if (msgs.length > 0) return msgs.join(" ");
    }
  }
  return `Request failed (${status})`;
}

function JobApplicationCard({
  orgSlug,
  orgName,
  jobSlug,
  jobTitle,
  signedIn,
  token,
  profileReady,
  onRequestAuth,
  onRequestCompleteProfile,
  onOpenMyApplications,
  onSessionExpired,
}: {
  orgSlug: string;
  orgName: string;
  jobSlug: string;
  jobTitle: string;
  signedIn: boolean;
  token: string;
  profileReady: boolean;
  onRequestAuth?: (orgSlug: string, jobSlug: string, mode: "login" | "register") => void;
  onRequestCompleteProfile?: (orgSlug: string, jobSlug: string) => void;
  onOpenMyApplications?: () => void;
  onSessionExpired?: () => void;
}) {
  const [preview, setPreview] = useState<ApplicationPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [closedMsg, setClosedMsg] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [coverNote, setCoverNote] = useState("");
  const [acceptedToken, setAcceptedToken] = useState<string | null>(null);
  const consentChecked = !!preview?.preview_token && acceptedToken === preview.preview_token;
  const [submitting, setSubmitting] = useState(false);
  const [submittedStatus, setSubmittedStatus] = useState<ApplicationStatus | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const reqSeqRef = useRef(0);

  useEffect(() => {
    if (!signedIn || !token || !profileReady) {
      setPreview(null);
      setLoading(false);
      return;
    }
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setError("");
    setClosedMsg("");
    fetch(
      `${API_BASE}/api/v1/careers/${encodeURIComponent(orgSlug)}/jobs/${encodeURIComponent(jobSlug)}/apply-preview`,
      {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      },
    )
      .then(async (res) => {
        if (seq !== reqSeqRef.current) return;
        const body = await res.json().catch(() => ({}));
        if (seq !== reqSeqRef.current) return;
        if (res.status === 401) {
          onSessionExpired?.();
          return;
        }
        if (res.status === 409) {
          setPreview(null);
          setClosedMsg(
            formatApiErrorMessage(body, res.status) ||
              "This opening is closed and is no longer accepting applications.",
          );
          return;
        }
        if (!res.ok) {
          throw new Error(formatApiErrorMessage(body, res.status));
        }
        const data = body as ApplicationPreview;
        setPreview(data);
        if (data.already_applied && data.existing_application) {
          setSubmittedStatus(data.existing_application.status);
        }
      })
      .catch((err) => {
        if (seq !== reqSeqRef.current) return;
        setError(errorText(err));
      })
      .finally(() => {
        if (seq === reqSeqRef.current) setLoading(false);
      });
  }, [orgSlug, jobSlug, signedIn, token, profileReady, reloadTick, onSessionExpired]);

  async function submitApplication(e: FormEvent) {
    e.preventDefault();
    if (!preview || !consentChecked || submitting) return;
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/careers/${encodeURIComponent(orgSlug)}/jobs/${encodeURIComponent(jobSlug)}/applications`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            consent_accepted: true,
            consent_version: preview.consent_version,
            preview_token: preview.preview_token,
            cover_note: coverNote.trim() || null,
          }),
        },
      );
      const body = await res.json().catch(() => ({}));
      if (res.status === 401) {
        onSessionExpired?.();
        return;
      }
      if (res.status === 409) {
        const msg = formatApiErrorMessage(body, res.status);
        setAcceptedToken(null);
        setPreview(null);
        if (msg.toLowerCase().includes("closed")) {
          setClosedMsg(msg);
        } else {
          setNotice(msg);
          setReloadTick((t) => t + 1);
        }
        return;
      }
      if (!res.ok) {
        throw new Error(formatApiErrorMessage(body, res.status));
      }
      const created = body as { status?: ApplicationStatus };
      setSubmittedStatus(created.status || "applied");
      setAcceptedToken(null);
      setCoverNote("");
      setNotice(`Application submitted for "${jobTitle}".`);
      setReloadTick((t) => t + 1);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSubmitting(false);
    }
  }

  if (!signedIn) {
    return (
      <section className="app-card" aria-label="Apply for this role">
        <h2>Apply for this role</h2>
        <p className="rec-tight">
          Sign in or create an Orgix account to apply for <strong>{jobTitle}</strong> at{" "}
          <strong>{orgName}</strong>. You will preview the limited fields shared with the
          hiring team and give explicit consent before submitting.
        </p>
        <div className="line rec-actions-left">
          <button
            type="button"
            className="solid"
            onClick={() => onRequestAuth?.(orgSlug, jobSlug, "login")}
          >
            Sign in to apply
          </button>
          <button
            type="button"
            className="chips-btn"
            onClick={() => onRequestAuth?.(orgSlug, jobSlug, "register")}
          >
            Create account to apply
          </button>
        </div>
      </section>
    );
  }

  if (!profileReady) {
    return (
      <section className="app-card" aria-label="Apply for this role">
        <h2>Complete your profile to apply</h2>
        <p className="rec-tight">
          Before applying to <strong>{jobTitle}</strong>, complete your basic Orgix
          candidate profile so you can review exactly which fields are shared.
        </p>
        <div className="line rec-actions-left">
          <button
            type="button"
            className="solid"
            onClick={() => onRequestCompleteProfile?.(orgSlug, jobSlug)}
          >
            Complete profile to apply
          </button>
        </div>
      </section>
    );
  }

  if (closedMsg) {
    return (
      <section className="app-card" aria-label="Applications closed">
        <h2>Applications closed</h2>
        <p className="error" role="alert">
          {closedMsg}
        </p>
      </section>
    );
  }

  if (loading && !preview) {
    return (
      <section className="app-card" aria-label="Apply for this role">
        <p>Loading your application preview…</p>
      </section>
    );
  }

  if (preview?.already_applied || submittedStatus) {
    const activeStatus = preview?.existing_application?.status || submittedStatus || "applied";
    return (
      <section className="app-card" aria-label="Application status">
        <div className="row">
          <h2>Application submitted</h2>
          <span className={appStatusBadgeClass(activeStatus)}>
            {APPLICATION_STATUS_LABELS[activeStatus]}
          </span>
        </div>
        {notice && (
          <p className="org-success" role="status">
            {notice}
          </p>
        )}
        <p className="rec-tight">
          You have already applied for <strong>{jobTitle}</strong> at{" "}
          <strong>{orgName}</strong>.
          {preview?.existing_application?.created_at
            ? ` Submitted ${fmtDate(preview.existing_application.created_at)}.`
            : ""}
          {" "}Human reviewers handle all stage moves — Orgix does not automatically reject or
          hire candidates.
        </p>
        {onOpenMyApplications && (
          <div className="line rec-actions-left">
            <button type="button" className="solid" onClick={onOpenMyApplications}>
              View My applications
            </button>
          </div>
        )}
      </section>
    );
  }

  if (!preview) {
    return (
      <section className="app-card" aria-label="Apply for this role">
        <h2>Apply for this role</h2>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button
          type="button"
          className="chips-btn"
          onClick={() => setReloadTick((t) => t + 1)}
        >
          <RefreshCw /> Retry preview
        </button>
      </section>
    );
  }

  const sp = preview.shared_preview;

  return (
    <section className="app-card" aria-label="Apply for this role">
      <h2>Apply for this role</h2>
      {notice && <p className="error" role="alert">{notice}</p>}
      <p className="rec-tight">
        Review the exact information that will be shared with <strong>{orgName}</strong> for
        this application. Nothing is sent until you check the consent box and submit.
      </p>

      <div className="app-consent-grid">
        <div className="app-preview-box">
          <h3>Shared with {orgName}</h3>
          <dl className="app-dl">
            <div>
              <dt>Full name</dt>
              <dd>{sp.full_name}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{sp.email}</dd>
            </div>
            <div>
              <dt>Experience</dt>
              <dd>{sp.experience_years} year{sp.experience_years === 1 ? "" : "s"}</dd>
            </div>
            <div>
              <dt>Location</dt>
              <dd>{sp.location || "Not provided"}</dd>
            </div>
            <div>
              <dt>Education</dt>
              <dd>{sp.education || "Not provided"}</dd>
            </div>
            <div>
              <dt>Skills</dt>
              <dd>{sp.skills.length > 0 ? sp.skills.join(", ") : "None listed"}</dd>
            </div>
          </dl>
        </div>

        <div className="app-preview-box app-private-box">
          <h3>Kept private (never shared)</h3>
          <ul className="app-private-list">
            {preview.excluded_fields.map((field) => (
              <li key={field}>{FIELD_LABELS[field] || field}</li>
            ))}
          </ul>
        </div>
      </div>

      <form className="rec-form app-submit-form" onSubmit={(e) => void submitApplication(e)}>
        <label>
          Optional note for the hiring team (shared with {orgName})
          <textarea
            name="cover_note"
            rows={3}
            maxLength={1500}
            value={coverNote}
            disabled={submitting}
            onChange={(e) => {
              setCoverNote(e.target.value);
              setAcceptedToken(null);
            }}
            placeholder="Share brief context on why this role interests you (optional)."
          />
        </label>

        <label className="app-consent-check">
          <input
            type="checkbox"
            checked={consentChecked}
            disabled={submitting}
            onChange={(e) => setAcceptedToken(e.target.checked ? preview.preview_token : null)}
          />
          <span>{preview.consent_text}</span>
        </label>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        <div className="line rec-actions-left">
          <button
            type="submit"
            className="solid"
            disabled={!consentChecked || submitting}
          >
            {submitting ? "Submitting…" : "Submit application"}
          </button>
        </div>
      </form>
    </section>
  );
}

// ---------------------------------------------------------------------------
// Account-Scoped Candidate "My Applications" View
// ---------------------------------------------------------------------------

export function MyApplicationsPage() {
  const { api } = useSpace();
  const [data, setData] = useState<MyApplicationList | null>(null);
  const [loading, setLoading] = useState(true);
  const [unsupported, setUnsupported] = useState(false);
  const [error, setError] = useState("");
  const [page, setPage] = useState(0);
  const reqSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setError("");
    try {
      const qs = new URLSearchParams({
        skip: String(page * JOBS_PAGE_SIZE),
        limit: String(JOBS_PAGE_SIZE),
      }).toString();
      const res = (await api(`/applications/me?${qs}`)) as MyApplicationList;
      if (seq !== reqSeqRef.current) return;
      setUnsupported(false);
      setData(res);
    } catch (e) {
      if (seq !== reqSeqRef.current) return;
      const status = errorStatus(e);
      if (status === 404 || status === 405) {
        setUnsupported(true);
        setData(null);
      } else {
        setError(errorText(e));
      }
    } finally {
      if (seq === reqSeqRef.current) setLoading(false);
    }
  }, [api, page]);

  useEffect(() => {
    void load();
  }, [load]);

  if (unsupported) {
    return (
      <div className="rec-page">
        <h1>My Applications</h1>
        <OlderBackendNotice />
      </div>
    );
  }

  return (
    <div className="rec-page">
      <div className="row">
        <div>
          <h1>My Applications</h1>
          <p className="rec-sub">
            Track roles you have applied to and the limited profile fields you shared.
          </p>
        </div>
        <button type="button" className="chips-btn" disabled={loading} onClick={() => void load()}>
          <RefreshCw /> Refresh
        </button>
      </div>

      <p className="careers-readonly-notice" role="status">
        Human hiring teams review every application. Orgix does not automatically reject, rank,
        or hire candidates.
      </p>

      {error && (
        <p className="error rec-alert" role="alert">
          {error}
        </p>
      )}

      <Panel title={`Applications (${data?.total ?? 0})`}>
        {loading && !data ? (
          <p>Loading your applications…</p>
        ) : !data || data.items.length === 0 ? (
          <Empty>
            <h3>No applications yet</h3>
            <p>Open any published organization careers link to preview and submit an application.</p>
          </Empty>
        ) : (
          <div className="rec-list" aria-busy={loading}>
            {data.items.map((item) => (
              <article key={item.id} className="rec-card" aria-label={item.job_title}>
                <div className="row">
                  <div>
                    <div className="rec-title-line">
                      <h3>{item.job_title}</h3>
                      <span className={appStatusBadgeClass(item.status)}>
                        {APPLICATION_STATUS_LABELS[item.status]}
                      </span>
                      {item.job_status === "closed" && (
                        <span className="org-badge muted">Opening closed</span>
                      )}
                    </div>
                    <div className="rec-meta">
                      <span>{item.organization_name}</span>
                      {item.job_department && <span>{item.job_department}</span>}
                      <span>
                        <MapPin /> {item.job_location}
                      </span>
                    </div>
                  </div>
                  {item.job_status === "published" && (
                    <a
                      className="chips-btn rec-link-btn"
                      href={`#careers/${item.organization_slug}/${item.job_slug}`}
                    >
                      <ExternalLink /> View role
                    </a>
                  )}
                </div>

                {item.status==="shortlist_review" && <OfferPanel key={item.id} applicationId={item.id}/> }
                {item.interviews?.map((interview, index) => (
                  <InterviewSchedule key={index} interview={interview} />
                ))}
                <div className="app-shared-summary">
                  <strong>Shared fields ({item.consent_version}):</strong>{" "}
                  {item.shared_fields.map((f) => FIELD_LABELS[f] || f).join(", ")}
                </div>

                {item.cover_note && (
                  <p className="rec-desc">
                    <strong>Your note:</strong> {item.cover_note}
                  </p>
                )}

                <div className="rec-foot">
                  <small>
                    Submitted {fmtDate(item.created_at)}
                    {item.status_updated_at
                      ? ` · Status updated ${fmtDate(item.status_updated_at)}`
                      : ""}
                  </small>
                </div>
              </article>
            ))}
          </div>
        )}
        {data && (
          <PaginationBar
            label="My applications pagination"
            page={page}
            pageSize={JOBS_PAGE_SIZE}
            total={data.total}
            disabled={loading}
            onPageChange={(nextPage) => setPage(nextPage)}
          />
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tenant-Scoped Staff Application Review Queue (Applied -> Screening -> Shortlist Review)
// ---------------------------------------------------------------------------

function StaffApplicationsPanel() {
  const { activeOrg, api, refreshOrgs } = useSpace();
  const org = activeOrg!;

  const [data, setData] = useState<StaffApplicationList | null>(null);
  const [loading, setLoading] = useState(true);
  const [authLost, setAuthLost] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyId, setBusyId] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [jobFilter, setJobFilter] = useState("");
  const [page, setPage] = useState(0);

  const mountedRef = useRef(true);
  const reqSeqRef = useRef(0);
  const authLostRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const handleAuthFailure = useCallback(() => {
    if (authLostRef.current) return;
    authLostRef.current = true;
    reqSeqRef.current += 1;
    if (mountedRef.current) {
      setAuthLost(true);
      setData(null);
      setLoading(false);
      setBusyId("");
      setNotice("");
      setError("Your access to this organization's applications changed. Refreshing permissions…");
    }
    void refreshOrgs(org.id);
  }, [org.id, refreshOrgs]);

  const load = useCallback(async () => {
    if (authLostRef.current) return;
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams();
      if (statusFilter) params.set("status", statusFilter);
      if (jobFilter) params.set("job_id", jobFilter);
      params.set("skip", String(page * JOBS_PAGE_SIZE));
      params.set("limit", String(JOBS_PAGE_SIZE));
      const res = (await api(
        `/organizations/${org.id}/applications?${params.toString()}`,
      )) as StaffApplicationList;
      if (!mountedRef.current || authLostRef.current || seq !== reqSeqRef.current) return;
      setData(res);
    } catch (e) {
      if (!mountedRef.current || authLostRef.current || seq !== reqSeqRef.current) return;
      const st = errorStatus(e);
      if (st === 403 || st === 404) {
        handleAuthFailure();
        return;
      }
      setError(errorText(e));
    } finally {
      if (mountedRef.current && !authLostRef.current && seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, [api, org.id, statusFilter, jobFilter, page, handleAuthFailure]);

  useEffect(() => {
    void load();
  }, [load]);

  async function moveStage(app: StaffApplication, nextStage: NextApplicationStage) {
    if (authLostRef.current) return;
    setBusyId(app.id);
    setError("");
    setNotice("");
    try {
      await api(`/organizations/${org.id}/applications/${app.id}/stage`, {
        expected_revision: app.revision,
        status: nextStage,
      });
      if (!mountedRef.current || authLostRef.current) return;
      setNotice(
        `Moved ${app.applicant_full_name} to ${APPLICATION_STATUS_LABELS[nextStage]}.`,
      );
      await load();
    } catch (e) {
      if (!mountedRef.current || authLostRef.current) return;
      const st = errorStatus(e);
      if (st === 403 || st === 404) {
        handleAuthFailure();
        return;
      }
      setError(errorText(e));
      if (st === 409) {
        await load();
      }
    } finally {
      if (mountedRef.current && !authLostRef.current) setBusyId("");
    }
  }

  if (authLost) {
    return (
      <Panel title="Access unavailable">
        <p className="error" role="alert">
          {error || "You no longer have access to this organization's applications."}
        </p>
      </Panel>
    );
  }

  const counts = data?.status_counts || { applied: 0, screening: 0, shortlist_review: 0 };

  return (
    <>
      <section className="org-stats" aria-label="Application stage counts">
        <div className="box">
          <small>Applied</small>
          <strong>{counts.applied}</strong>
        </div>
        <div className="box">
          <small>Screening</small>
          <strong>{counts.screening}</strong>
        </div>
        <div className="box">
          <small>Shortlist review</small>
          <strong>{counts.shortlist_review}</strong>
        </div>
      </section>

      <div className="careers-readonly-notice" role="status">
        <strong>Human review queue:</strong> Advance applications strictly from Applied →
        Screening → Shortlist review. Private candidate records (phone, bio, resume, external
        links, AI scores, mock interviews) are never exposed here. No automatic hiring or rejection.
      </div>

      {error && (
        <p className="error rec-alert" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="org-success rec-alert" role="status">
          {notice}
        </p>
      )}

      <Panel
        title={`Applications (${data?.total ?? 0})`}
        action={
          <button
            type="button"
            className="chips-btn"
            disabled={loading}
            onClick={() => void load()}
          >
            <RefreshCw /> Refresh
          </button>
        }
      >
        <div className="rec-filters">
          <select
            aria-label="Filter applications by stage"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="">All stages</option>
            <option value="applied">Applied</option>
            <option value="screening">Screening</option>
            <option value="shortlist_review">Shortlist review</option>
          </select>

          {data && data.jobs.length > 0 && (
            <select
              aria-label="Filter applications by job"
              value={jobFilter}
              onChange={(e) => {
                setJobFilter(e.target.value);
                setPage(0);
              }}
            >
              <option value="">All roles</option>
              {data.jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title} ({j.application_count})
                </option>
              ))}
            </select>
          )}
        </div>

        {loading && !data ? (
          <p>Loading applications…</p>
        ) : !data || data.items.length === 0 ? (
          <Empty>
            <h3>No applications yet</h3>
            <p>
              Applications submitted from your published openings will appear here for human
              review.
            </p>
          </Empty>
        ) : (
          <div className="rec-list" aria-busy={loading}>
            {data.items.map((app) => {
              const isBusy = busyId === app.id;
              return (
                <article
                  key={app.id}
                  className="rec-card"
                  aria-label={`${app.applicant_full_name} application`}
                >
                  <div className="row">
                    <div>
                      <div className="rec-title-line">
                        <h3>{app.applicant_full_name}</h3>
                        <span className={appStatusBadgeClass(app.status)}>
                          {APPLICATION_STATUS_LABELS[app.status]}
                        </span>
                      </div>
                      <div className="rec-meta">
                        <span>{app.applicant_email}</span>
                        <span>{app.job_title}</span>
                        <span>
                          {app.experience_years} yr{app.experience_years === 1 ? "" : "s"} exp
                        </span>
                        {app.location && (
                          <span>
                            <MapPin /> {app.location}
                          </span>
                        )}
                        {app.education && <span>{app.education}</span>}
                      </div>
                    </div>
                  </div>

                  {app.skills.length > 0 && (
                    <div className="rec-skills">
                      {app.skills.map((skill) => (
                        <span key={skill} className="rec-skill-chip">
                          {skill}
                        </span>
                      ))}
                    </div>
                  )}

                  {app.cover_note && (
                    <p className="rec-desc">
                      <strong>Applicant note:</strong> {app.cover_note}
                    </p>
                  )}

                  <div className="rec-foot">
                    <small>
                      Rev {app.revision} · Applied {fmtDate(app.created_at)}
                      {app.status_updated_by_name
                        ? ` · Moved by ${app.status_updated_by_name}`
                        : ""}
                    </small>

                    <div className="line rec-actions-left">
                      {app.next_status === "screening" && (
                        <button
                          type="button"
                          className="solid"
                          disabled={isBusy}
                          onClick={() => void moveStage(app, "screening")}
                        >
                          {isBusy ? "Moving…" : "Move to Screening"}
                        </button>
                      )}
                      {app.next_status === "shortlist_review" && (
                        <button
                          type="button"
                          className="solid"
                          disabled={isBusy}
                          onClick={() => void moveStage(app, "shortlist_review")}
                        >
                          {isBusy ? "Moving…" : "Move to Shortlist Review"}
                        </button>
                      )}
                      {app.next_status === null && (
                        <small className="rec-wait">
                          Shortlist review reached
                        </small>
                      )}
                    </div>
                  </div>
                  {app.can_manage_interviews && <OfferPanel applicationId={app.id} staff/>}
                  {app.can_manage_interviews && (
                    <StaffInterviews
                      application={app}
                      onRefresh={load}
                      onAccessLost={handleAuthFailure}
                    />
                  )}
                </article>
              );
            })}
          </div>
        )}
        {data && (
          <PaginationBar
            label="Staff applications pagination"
            page={page}
            pageSize={JOBS_PAGE_SIZE}
            total={data.total}
            disabled={loading}
            onPageChange={(nextPage) => setPage(nextPage)}
          />
        )}
      </Panel>
    </>
  );
}
