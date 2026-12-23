import OrganizationSetup from "./OrganizationSetup";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Reporting } from "./Reporting";
import {
  Building2,
  Check,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import {
  AIActionConfirmResult,
  AIActionPlan,
  AuditLogEntry,
  Employee,
  EmployeeDirectory,
  Empty,
  Invitation,
  OrgMember,
  OrgRole,
  OrgSummary,
  Organization,
  Panel,
  errorText,
  isStaffRole,
  useSpace,
} from "./shared";

function fmtDate(iso?: string | null) {
  if (!iso) return "—";
  const parsed = Date.parse(iso.endsWith("Z") ? iso : iso + "Z");
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function CopyButton({ value, label }: { value: string; label: string }) {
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

export function OlderBackendNotice() {
  return (
    <Panel title="Server update required">
      <p>
        Organization, employee directory, and authorized AI actions are not yet
        available on this backend server. Your personal Orgix workspace,
        candidate profile, documents, and interview prep continue to work
        normally.
      </p>
    </Panel>
  );
}

type InvitePreviewData = {
  organization_name: string;
  email: string;
  role: OrgRole;
  department?: string | null;
  job_title?: string | null;
  expires_at: string;
};

type BoundInvitePreview = {
  token: string;
  data: InvitePreviewData;
};

export function AcceptInviteCard({ onAccepted }: { onAccepted?: () => void }) {
  const { api, pendingInviteToken, clearPendingInvite, refreshOrgs, go } =
    useSpace();
  const [input, setInput] = useState(pendingInviteToken);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [preview, setPreview] = useState<BoundInvitePreview | null>(null);
  const mountedRef = useRef(true);
  const inputRef = useRef(input);
  inputRef.current = input;
  const previewReqRef = useRef(0);
  const prevPendingRef = useRef(pendingInviteToken);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      previewReqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    if (pendingInviteToken === prevPendingRef.current) return;
    prevPendingRef.current = pendingInviteToken;
    // Invalidate any in-flight preview whenever the pending invite token changes.
    previewReqRef.current += 1;
    setBusy(false);
    setPreview(null);
    setError("");
    if (pendingInviteToken) {
      inputRef.current = pendingInviteToken;
      setInput(pendingInviteToken);
      setSuccess("");
    }
  }, [pendingInviteToken]);

  const activePreview =
    preview && preview.token === input.trim() ? preview : null;

  async function runPreview(rawToken: string) {
    const trimmed = rawToken.trim();
    if (!trimmed) return;
    const reqId = ++previewReqRef.current;
    setBusy(true);
    setError("");
    setSuccess("");
    setPreview(null);
    try {
      const data = (await api("/invitations/preview", {
        token: trimmed,
      })) as InvitePreviewData;
      if (
        !mountedRef.current ||
        reqId !== previewReqRef.current ||
        inputRef.current.trim() !== trimmed
      ) {
        return;
      }
      setPreview({ token: trimmed, data });
    } catch (e) {
      if (
        !mountedRef.current ||
        reqId !== previewReqRef.current ||
        inputRef.current.trim() !== trimmed
      ) {
        return;
      }
      setError(errorText(e));
    } finally {
      if (mountedRef.current && reqId === previewReqRef.current) {
        setBusy(false);
      }
    }
  }

  async function runAccept() {
    if (!activePreview) {
      setError("Review the current invite link or code before accepting.");
      return;
    }
    const tokenToAccept = activePreview.token;
    if (inputRef.current.trim() !== tokenToAccept) {
      setPreview(null);
      setError("The invite link changed. Review it again before accepting.");
      return;
    }
    const reqId = ++previewReqRef.current;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await api("/invitations/accept", { token: tokenToAccept });
      if (!mountedRef.current || reqId !== previewReqRef.current) return;
      const orgId = result?.organization?.id as string | undefined;
      const orgName = result?.organization?.name || "organization";
      prevPendingRef.current = "";
      clearPendingInvite();
      setPreview(null);
      inputRef.current = "";
      setInput("");
      await refreshOrgs(orgId);
      if (!mountedRef.current) return;
      setSuccess(`Joined ${orgName}.`);
      onAccepted?.();
      go("Organization");
    } catch (e) {
      if (!mountedRef.current || reqId !== previewReqRef.current) return;
      setError(errorText(e));
    } finally {
      if (mountedRef.current && reqId === previewReqRef.current) {
        setBusy(false);
      }
    }
  }

  return (
    <Panel title="Accept an invitation">
      <p>
        Paste an invite link or code shared by your organization admin. Only an
        account signed in with the invited email address can redeem it.
      </p>
      <div className="org-inline-form">
        <label style={{ flex: 1, margin: 0 }}>
          Invite link or code
          <input
            aria-label="Invite link or code"
            placeholder="Paste #accept-invite link or invite code"
            value={input}
            onChange={(e) => {
              const nextValue = e.target.value;
              previewReqRef.current += 1;
              inputRef.current = nextValue;
              setInput(nextValue);
              setPreview(null);
              setError("");
              setSuccess("");
              setBusy(false);
            }}
          />
        </label>
        <button
          type="button"
          className="solid"
          disabled={busy || input.trim().length < 16}
          onClick={() => runPreview(input)}
        >
          <KeyRound />
          {busy ? "Checking…" : "Review invite"}
        </button>
      </div>
      {activePreview && (
        <div
          className="org-plan-card"
          role="region"
          aria-label="Invitation preview"
        >
          <div className="row">
            <strong>{activePreview.data.organization_name}</strong>
            <span className="org-badge">{activePreview.data.role}</span>
          </div>
          <p>
            Invited email: <b>{activePreview.data.email}</b>
            {activePreview.data.department
              ? ` · Department: ${activePreview.data.department}`
              : ""}
            {activePreview.data.job_title
              ? ` · Title: ${activePreview.data.job_title}`
              : ""}
          </p>
          <small>Expires {fmtDate(activePreview.data.expires_at)}</small>
          <div className="chips" style={{ justifyContent: "start" }}>
            <button
              type="button"
              className="solid"
              disabled={busy}
              onClick={runAccept}
            >
              Accept invitation
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                previewReqRef.current += 1;
                setPreview(null);
                prevPendingRef.current = "";
                clearPendingInvite();
              }}
            >
              Dismiss
            </button>
          </div>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {success && (
        <p className="org-success" role="status">
          {success}
        </p>
      )}
    </Panel>
  );
}

export function OrgixAiActionsPanel({
  onChanged,
  initialInstruction = "",
  compact = false,
}: {
  onChanged?: () => void;
  initialInstruction?: string;
  compact?: boolean;
}) {
  const { activeOrg, api, orgsSupported } = useSpace();
  const [instruction, setInstruction] = useState("");
  const [plans, setPlans] = useState<AIActionPlan[]>([]);
  const [activePlan, setActivePlan] = useState<AIActionPlan | null>(null);
  const [handoff, setHandoff] = useState<AIActionConfirmResult | null>(null);
  const [clarEmail, setClarEmail] = useState("");
  const [clarRole, setClarRole] = useState("employee");
  const [clarDept, setClarDept] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [idemKeys, setIdemKeys] = useState<Record<string, string>>({});

  const currentOrgId = activeOrg?.id || "";
  const orgIdRef = useRef(currentOrgId);
  orgIdRef.current = currentOrgId;
  const mountedRef = useRef(true);
  const plansReqRef = useRef(0);
  const actionReqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      plansReqRef.current += 1;
      actionReqRef.current += 1;
    };
  }, []);

  const canAct = !!activeOrg && isStaffRole(activeOrg.role);

  const loadPlans = useCallback(async () => {
    if (!currentOrgId || !canAct || !orgsSupported) return;
    const targetOrgId = currentOrgId;
    const reqId = ++plansReqRef.current;
    try {
      const data = await api(`/organizations/${targetOrgId}/ai/actions`);
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== plansReqRef.current
      ) {
        return;
      }
      setPlans(Array.isArray(data) ? data : []);
    } catch {
      // Keep UI clean; explicit errors appear on actions.
    }
  }, [api, canAct, currentOrgId, orgsSupported]);

  useEffect(() => {
    plansReqRef.current += 1;
    actionReqRef.current += 1;
    setInstruction(initialInstruction);
    setPlans([]);
    setActivePlan(null);
    setHandoff(null);
    setClarEmail("");
    setClarRole("employee");
    setClarDept("");
    setIdemKeys({});
    setBusy(false);
    setError("");
    void loadPlans();
  }, [currentOrgId, loadPlans, initialInstruction]);

  if (!orgsSupported) return null;
  if (!activeOrg) {
    return (
      <Panel title="Orgix AI Actions">
        <p>Create or join an organization to run authorized HR actions.</p>
      </Panel>
    );
  }
  if (!canAct) {
    return (
      <Panel title="Orgix AI Actions">
        <p>
          Your role in <b>{activeOrg.name}</b> is{" "}
          <span className="org-badge">{activeOrg.role}</span>. Only owner,
          admin, and HR members can prepare or confirm invitation actions.
        </p>
      </Panel>
    );
  }

  async function submitPlan(
    text: string,
    overrides?: { email?: string; role?: string; department?: string },
  ) {
    if (!activeOrg) return;
    const targetOrgId = activeOrg.id;
    const reqId = ++actionReqRef.current;
    setBusy(true);
    setError("");
    setHandoff(null);
    try {
      const plan: AIActionPlan = await api(
        `/organizations/${targetOrgId}/ai/actions/plan`,
        { instruction: text, ...(overrides ? { overrides } : {}) },
      );
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setActivePlan(plan);
      setClarEmail(plan.parsed_params?.email || "");
      setClarRole(plan.parsed_params?.role || "employee");
      setClarDept(plan.parsed_params?.department || "");
      if (plan.status === "pending_confirmation") {
        setIdemKeys((prev) => ({
          ...prev,
          [plan.id]: prev[plan.id] || `orgix-${crypto.randomUUID()}`,
        }));
      }
      await loadPlans();
    } catch (e) {
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setError(errorText(e));
    } finally {
      if (
        mountedRef.current &&
        orgIdRef.current === targetOrgId &&
        reqId === actionReqRef.current
      ) {
        setBusy(false);
      }
    }
  }

  async function confirmPlan(plan: AIActionPlan) {
    if (!activeOrg || plan.organization_id !== activeOrg.id) return;
    const targetOrgId = activeOrg.id;
    const reqId = ++actionReqRef.current;
    setBusy(true);
    setError("");
    const key = idemKeys[plan.id] || `orgix-${crypto.randomUUID()}`;
    setIdemKeys((prev) => ({ ...prev, [plan.id]: key }));
    try {
      const result: AIActionConfirmResult = await api(
        `/organizations/${targetOrgId}/ai/actions/${plan.id}/confirm`,
        { idempotency_key: key },
      );
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setHandoff(result);
      setActivePlan(result.plan);
      setInstruction("");
      await loadPlans();
      if (mountedRef.current && orgIdRef.current === targetOrgId) {
        onChanged?.();
      }
    } catch (e) {
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setError(errorText(e));
    } finally {
      if (
        mountedRef.current &&
        orgIdRef.current === targetOrgId &&
        reqId === actionReqRef.current
      ) {
        setBusy(false);
      }
    }
  }

  async function cancelPlan(plan: AIActionPlan) {
    if (!activeOrg || plan.organization_id !== activeOrg.id) return;
    const targetOrgId = activeOrg.id;
    const reqId = ++actionReqRef.current;
    setBusy(true);
    setError("");
    try {
      const updated: AIActionPlan = await api(
        `/organizations/${targetOrgId}/ai/actions/${plan.id}/cancel`,
        {},
      );
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setActivePlan(updated);
      await loadPlans();
    } catch (e) {
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== actionReqRef.current
      ) {
        return;
      }
      setError(errorText(e));
    } finally {
      if (
        mountedRef.current &&
        orgIdRef.current === targetOrgId &&
        reqId === actionReqRef.current
      ) {
        setBusy(false);
      }
    }
  }

  return (
    <Panel
      title="Orgix AI Authorized Action"
      action={<span className="org-badge">{activeOrg.role}</span>}
    >
      <p>
        Deterministic invite planner for <b>{activeOrg.name}</b>. Every action
        generates a durable preview plan and requires your explicit confirmation
        before creating a single-use invitation. No arbitrary tools or automatic
        emails are executed.
      </p>
      <form
        className="org-inline-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submitPlan(instruction);
        }}
      >
        <label style={{ flex: 1, margin: 0 }}>
          Action instruction
          <input
            aria-label="Action instruction"
            placeholder="Invite jane@example.com as an employee"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            maxLength={500}
            required
          />
        </label>
        <button className="solid" disabled={busy || !instruction.trim()}>
          <Sparkles />
          {busy ? "Preparing…" : "Preview plan"}
        </button>
      </form>
      <div className="chips" style={{ justifyContent: "start" }}>
        {[
          "Invite jane@example.com as an employee",
          ...(activeOrg.role === "owner" || activeOrg.role === "admin"
            ? ["Invite sam@example.com as hr in the People team"]
            : []),
        ].map((sample) => (
          <button
            key={sample}
            type="button"
            onClick={() => setInstruction(sample)}
          >
            {sample}
          </button>
        ))}
      </div>

      {activePlan && activePlan.status === "needs_clarification" && (
        <div
          className="org-plan-card"
          role="region"
          aria-label="Clarification required"
        >
          <div className="row">
            <strong>Clarification required</strong>
            <span className="org-badge warn">needs_clarification</span>
          </div>
          <p>{activePlan.clarification_message}</p>
          <form
            className="org-inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void submitPlan(activePlan.raw_instruction, {
                email: clarEmail.trim(),
                role: clarRole,
                ...(clarDept.trim() ? { department: clarDept.trim() } : {}),
              });
            }}
          >
            <label style={{ flex: 1, margin: 0 }}>
              Email
              <input
                type="email"
                required
                value={clarEmail}
                onChange={(e) => setClarEmail(e.target.value)}
                placeholder="jane@example.com"
              />
            </label>
            <label style={{ minWidth: 140, margin: 0 }}>
              Role
              <select
                value={clarRole}
                onChange={(e) => setClarRole(e.target.value)}
              >
                <option value="employee">employee</option>
                {(activeOrg.role === "owner" || activeOrg.role === "admin") && (
                  <option value="hr">hr</option>
                )}
                {activeOrg.role === "owner" && (
                  <option value="admin">admin</option>
                )}
              </select>
            </label>
            <label style={{ flex: 1, margin: 0 }}>
              Department (optional)
              <input
                value={clarDept}
                onChange={(e) => setClarDept(e.target.value)}
                placeholder="Engineering"
              />
            </label>
            <button className="solid" disabled={busy}>
              Update preview
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => cancelPlan(activePlan)}
            >
              Cancel
            </button>
          </form>
        </div>
      )}

      {activePlan && activePlan.status === "pending_confirmation" && (
        <div
          className="org-plan-card"
          role="region"
          aria-label="Action plan preview"
        >
          <div className="row">
            <strong>{activePlan.summary}</strong>
            <span className="org-badge">pending_confirmation</span>
          </div>
          <p>
            Email: <b>{activePlan.parsed_params.email}</b> · Role:{" "}
            <b>{activePlan.parsed_params.role}</b>
            {activePlan.parsed_params.department
              ? ` · Department: ${activePlan.parsed_params.department}`
              : ""}
            {activePlan.parsed_params.job_title
              ? ` · Title: ${activePlan.parsed_params.job_title}`
              : ""}
          </p>
          <small>
            Plan expires {fmtDate(activePlan.expires_at)}. Confirming creates a
            72-hour single-use invitation and logs an audit event.
          </small>
          <div className="chips" style={{ justifyContent: "start" }}>
            <button
              type="button"
              className="solid"
              disabled={busy}
              onClick={() => confirmPlan(activePlan)}
            >
              <ShieldCheck />
              {busy ? "Executing…" : "Confirm & create invite"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => cancelPlan(activePlan)}
            >
              <X />
              Cancel plan
            </button>
          </div>
        </div>
      )}

      {handoff && handoff.invite_code && (
        <div
          className="org-invite-handoff"
          role="region"
          aria-label="Invitation handoff"
        >
          <div className="row">
            <strong>Invitation created — share securely</strong>
            <span className="org-badge ok">single-use</span>
          </div>
          <p>
            No email was sent. Copy this link or code now — for security, the
            raw token is shown <b>only once</b> and is not stored in plaintext.
          </p>
          {handoff.invite_url && (
            <div className="org-copy-row">
              <input
                readOnly
                aria-label="Invitation link"
                value={handoff.invite_url}
              />
              <CopyButton value={handoff.invite_url} label="Copy link" />
            </div>
          )}
          <div className="org-copy-row">
            <input
              readOnly
              aria-label="Invitation code"
              value={handoff.invite_code}
            />
            <CopyButton value={handoff.invite_code} label="Copy code" />
          </div>
        </div>
      )}

      {error && <p role="alert">{error}</p>}

      {!compact && plans.length > 0 && (
        <div className="org-list-block">
          <h3>Recent AI plans</h3>
          {plans.slice(0, 6).map((p) => (
            <div className="line" key={p.id}>
              <Sparkles />
              <span>
                <b>{p.summary}</b>
                <br />
                <small>{fmtDate(p.created_at)}</small>
              </span>
              <span
                className={
                  "org-badge " +
                  (p.status === "executed"
                    ? "ok"
                    : p.status === "needs_clarification"
                      ? "warn"
                      : "")
                }
              >
                {p.status}
              </span>
              {(p.status === "pending_confirmation" ||
                p.status === "needs_clarification") && (
                <button
                  type="button"
                  className="link"
                  onClick={() => setActivePlan(p)}
                >
                  Open
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}

function OrganizationTenantContent({
  activeOrg,
  api,
  userId,
  orgsSupported,
  refreshOrgs,
}: {
  activeOrg: Organization;
  api: (path: string, body?: unknown, method?: string) => Promise<any>;
  userId: string;
  orgsSupported: boolean;
  refreshOrgs: (preferOrgId?: string) => Promise<void>;
}) {
  const [tab, setTab] = useState<
    "overview" | "ai" | "members" | "invites" | "audit"
  >("overview");
  const [summary, setSummary] = useState<OrgSummary | null>(null);
  const [members, setMembers] = useState<OrgMember[]>([]);
  const [invites, setInvites] = useState<Invitation[]>([]);
  const [audits, setAudits] = useState<AuditLogEntry[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const orgIdRef = useRef(activeOrg.id);
  orgIdRef.current = activeOrg.id;
  const mountedRef = useRef(true);
  const loadReqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      loadReqRef.current += 1;
    };
  }, []);

  const staff = isStaffRole(activeOrg.role);
  const canManageMembers =
    activeOrg.role === "owner" || activeOrg.role === "admin";

  const loadOrgDetails = useCallback(async () => {
    if (!orgsSupported) {
      setSummary(null);
      setMembers([]);
      setInvites([]);
      setAudits([]);
      return;
    }
    const targetOrgId = activeOrg.id;
    const targetRole = activeOrg.role;
    const reqId = ++loadReqRef.current;
    setError("");
    try {
      const [sumData, memData] = await Promise.all([
        api(`/organizations/${targetOrgId}/summary`),
        api(`/organizations/${targetOrgId}/members`),
      ]);
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== loadReqRef.current
      ) {
        return;
      }
      setSummary(sumData);
      setMembers(Array.isArray(memData) ? memData : []);
      if (isStaffRole(targetRole)) {
        const [invData, audData] = await Promise.all([
          api(`/organizations/${targetOrgId}/invitations`),
          api(`/organizations/${targetOrgId}/audit-logs?limit=40`),
        ]);
        if (
          !mountedRef.current ||
          orgIdRef.current !== targetOrgId ||
          reqId !== loadReqRef.current
        ) {
          return;
        }
        setInvites(Array.isArray(invData) ? invData : []);
        setAudits(Array.isArray(audData) ? audData : []);
      } else {
        setInvites([]);
        setAudits([]);
      }
    } catch (e) {
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== loadReqRef.current
      ) {
        return;
      }
      setError(errorText(e));
    }
  }, [activeOrg.id, activeOrg.role, api, orgsSupported]);

  useEffect(() => {
    void loadOrgDetails();
  }, [loadOrgDetails]);

  async function updateMemberRole(member: OrgMember, role: OrgRole) {
    const targetOrgId = activeOrg.id;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(
        `/organizations/${targetOrgId}/members/${member.id}`,
        { role },
        "PATCH",
      );
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setNotice(`Updated ${member.full_name}'s role to ${role}.`);
      await loadOrgDetails();
      await refreshOrgs(targetOrgId);
    } catch (e) {
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setError(errorText(e));
    } finally {
      if (mountedRef.current && orgIdRef.current === targetOrgId) {
        setBusy(false);
      }
    }
  }

  async function removeMember(member: OrgMember) {
    const targetOrgId = activeOrg.id;
    if (!confirm(`Remove ${member.full_name} from ${activeOrg.name}?`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(
        `/organizations/${targetOrgId}/members/${member.id}`,
        undefined,
        "DELETE",
      );
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setNotice(`Removed ${member.full_name}.`);
      await loadOrgDetails();
      await refreshOrgs(targetOrgId);
    } catch (e) {
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setError(errorText(e));
    } finally {
      if (mountedRef.current && orgIdRef.current === targetOrgId) {
        setBusy(false);
      }
    }
  }

  async function revokeInvite(inv: Invitation) {
    const targetOrgId = activeOrg.id;
    setBusy(true);
    setError("");
    try {
      await api(
        `/organizations/${targetOrgId}/invitations/${inv.id}/revoke`,
        {},
      );
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setNotice(`Revoked invitation for ${inv.email}.`);
      await loadOrgDetails();
    } catch (e) {
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setError(errorText(e));
    } finally {
      if (mountedRef.current && orgIdRef.current === targetOrgId) {
        setBusy(false);
      }
    }
  }

  const user = { id: userId };

  return (
    <>
      {error && <p role="alert">{error}</p>}
      {notice && (
        <p className="org-success" role="status">
          {notice}
        </p>
      )}
      <div
        className="org-tabs"
        role="tablist"
        aria-label="Organization sections"
      >
        {(
          [
            ["overview", "Overview"],
            ...(staff ? [["ai", "Orgix AI Actions"]] : []),
            ["members", `Members (${members.length})`],
            ...(staff ? [["invites", `Invitations (${invites.length})`]] : []),
            ...(staff ? [["audit", "Audit Log"]] : []),
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            className={tab === key ? "selected" : ""}
            onClick={() => setTab(key as typeof tab)}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <>
          <div className="org-stats">
            <div className="box">
              <small>Active employees</small>
              <strong>{summary?.active_employees ?? "—"}</strong>
            </div>
            <div className="box">
              <small>Active members</small>
              <strong>{summary?.active_members ?? "—"}</strong>
            </div>
            <div className="box">
              <small>Departments</small>
              <strong>{summary?.departments_count ?? "—"}</strong>
            </div>
            {staff && (
              <div className="box">
                <small>Pending invitations</small>
                <strong>{summary?.pending_invitations ?? "—"}</strong>
              </div>
            )}
          </div>
          <Panel
            title={activeOrg.name}
            action={<span className="org-badge">{activeOrg.role}</span>}
          >
            <p>{activeOrg.description || "No description added yet."}</p>
            <small>
              Slug: <code>{activeOrg.slug}</code>
              {activeOrg.industry ? ` · Industry: ${activeOrg.industry}` : ""}
              {" · "}Created {fmtDate(activeOrg.created_at)}
            </small>
          </Panel>
          {canManageMembers && (
            <OrganizationSetup
              key={"setup-" + activeOrg.id}
              orgId={activeOrg.id}
            />
          )}
          {staff && (
            <ProfessionalProfile
              key={"profile-" + activeOrg.id}
              orgId={activeOrg.id}
            />
          )}
          {staff && (
            <OrgixAiActionsPanel
              key={activeOrg.id}
              compact
              onChanged={() => void loadOrgDetails()}
            />
          )}
        </>
      )}

      {tab === "ai" && staff && (
        <OrgixAiActionsPanel
          key={activeOrg.id}
          onChanged={() => void loadOrgDetails()}
        />
      )}

      {tab === "members" && (
        <Panel title="Organization members">
          {members.length === 0 ? (
            <Empty>No active members found.</Empty>
          ) : (
            <div className="org-table-wrap">
              <table className="org-table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    {canManageMembers && <th>Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {members.map((m) => {
                    const isSelf = m.user_id === user.id;
                    const canEditRow =
                      canManageMembers &&
                      (activeOrg.role === "owner" ||
                        (m.role !== "owner" && m.role !== "admin"));
                    return (
                      <tr key={m.id}>
                        <td>
                          {m.full_name} {isSelf && <small>(you)</small>}
                        </td>
                        <td>{m.email}</td>
                        <td>
                          {canEditRow ? (
                            <select
                              aria-label={`Role for ${m.full_name}`}
                              value={m.role}
                              disabled={busy}
                              onChange={(e) =>
                                void updateMemberRole(
                                  m,
                                  e.target.value as OrgRole,
                                )
                              }
                            >
                              <option value="employee">employee</option>
                              <option value="hr">hr</option>
                              {activeOrg.role === "owner" && (
                                <>
                                  <option value="admin">admin</option>
                                  <option value="owner">owner</option>
                                </>
                              )}
                            </select>
                          ) : (
                            <span className="org-badge">{m.role}</span>
                          )}
                        </td>
                        {canManageMembers && (
                          <td>
                            {canEditRow && (
                              <button
                                type="button"
                                className="danger"
                                disabled={busy}
                                onClick={() => void removeMember(m)}
                              >
                                <Trash2 /> Remove
                              </button>
                            )}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {tab === "invites" && staff && (
        <Panel title="Invitations">
          {invites.length === 0 ? (
            <Empty>
              No invitations yet. Use Orgix AI Actions to invite someone.
            </Empty>
          ) : (
            invites.map((inv) => (
              <div className="line" key={inv.id}>
                <KeyRound />
                <span>
                  <b>{inv.email}</b> · {inv.role}
                  {inv.department ? ` · ${inv.department}` : ""}
                  <br />
                  <small>Expires {fmtDate(inv.expires_at)}</small>
                </span>
                <span
                  className={
                    "org-badge " +
                    (inv.status === "accepted"
                      ? "ok"
                      : inv.status === "pending"
                        ? "warn"
                        : "")
                  }
                >
                  {inv.status}
                </span>
                {inv.status === "pending" &&
                  (activeOrg.role === "owner" ||
                    (activeOrg.role === "admin" &&
                      (inv.role === "hr" || inv.role === "employee")) ||
                    (activeOrg.role === "hr" && inv.role === "employee")) && (
                    <button
                      type="button"
                      className="danger"
                      disabled={busy}
                      onClick={() => void revokeInvite(inv)}
                    >
                      Revoke
                    </button>
                  )}
              </div>
            ))
          )}
        </Panel>
      )}

      {tab === "audit" && staff && (
        <Panel title="Audit log">
          {audits.length === 0 ? (
            <Empty>No audit events recorded yet.</Empty>
          ) : (
            audits.map((entry) => (
              <div className="line" key={entry.id}>
                <ShieldCheck />
                <span>
                  <b>{entry.action}</b> ·{" "}
                  {entry.actor_name || "System / removed user"}
                  <br />
                  <small>
                    {fmtDate(entry.created_at)} ·{" "}
                    {Object.entries(entry.metadata_json || {})
                      .map(([k, v]) => `${k}: ${String(v)}`)
                      .join(" · ") || entry.target_type}
                  </small>
                </span>
                <small>{entry.target_type}</small>
              </div>
            ))
          )}
        </Panel>
      )}
    </>
  );
}

export function OrganizationPage() {
  const {
    orgs,
    activeOrg,
    orgsSupported,
    orgsLoading,
    orgsError,
    selectOrg,
    refreshOrgs,
    api,
    user,
  } = useSpace();
  const [createOpen, setCreateOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function handleCreateOrg(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const form = new FormData(formEl);
    const name = String(form.get("name") || "").trim();
    const industry = String(form.get("industry") || "").trim();
    const description = String(form.get("description") || "").trim();
    if (!name) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await api("/organizations", {
        name,
        industry: industry || null,
        description: description || null,
      });
      await refreshOrgs(created.id);
      setCreateOpen(false);
      setNotice(`Created ${created.name}. You are the organization owner.`);
      formEl.reset();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (!orgsSupported) {
    return (
      <>
        <h1>Organization</h1>
        <OlderBackendNotice />
      </>
    );
  }

  return (
    <>
      <div className="row">
        <div>
          <h1>Organization</h1>
          <p style={{ margin: "4px 0 0" }}>
            Multi-tenant workspace management, role-based access, invitations,
            and audit history.
          </p>
        </div>
        <div className="chips" style={{ margin: 0 }}>
          <button type="button" onClick={() => void refreshOrgs(activeOrg?.id)}>
            <RefreshCw /> Refresh
          </button>
          <button
            type="button"
            className="solid"
            onClick={() => setCreateOpen((v) => !v)}
          >
            <Plus /> Create organization
          </button>
        </div>
      </div>

      {orgsError && <p role="alert">{orgsError}</p>}
      {error && <p role="alert">{error}</p>}
      {notice && (
        <p className="org-success" role="status">
          {notice}
        </p>
      )}

      {(createOpen || (!orgsLoading && orgs.length === 0)) && (
        <Panel title="Create an organization">
          <p>
            You will become the active <b>owner</b> of this organization. Legacy
            accounts are not auto-enrolled.
          </p>
          <form onSubmit={handleCreateOrg}>
            <div className="grid">
              <label>
                Organization name
                <input
                  name="name"
                  required
                  minLength={2}
                  maxLength={120}
                  placeholder="Acme People Ops"
                />
              </label>
              <label>
                Industry (optional)
                <input
                  name="industry"
                  maxLength={100}
                  placeholder="Software, Healthcare, Finance…"
                />
              </label>
            </div>
            <label>
              Description (optional)
              <textarea
                name="description"
                rows={2}
                maxLength={1000}
                placeholder="What does this organization focus on?"
              />
            </label>
            <div className="chips" style={{ justifyContent: "start" }}>
              <button className="solid" disabled={busy}>
                <Building2 />
                {busy ? "Creating…" : "Create organization"}
              </button>
              {orgs.length > 0 && (
                <button type="button" onClick={() => setCreateOpen(false)}>
                  Cancel
                </button>
              )}
            </div>
          </form>
        </Panel>
      )}

      <AcceptInviteCard />

      {orgs.length > 0 && (
        <Panel title="Your organizations">
          <div className="org-switch-grid">
            {orgs.map((org) => (
              <button
                key={org.id}
                type="button"
                className={
                  "org-switch-card " +
                  (activeOrg?.id === org.id ? "selected" : "")
                }
                onClick={() => {
                  setError("");
                  setNotice("");
                  selectOrg(org.id);
                }}
              >
                <div className="row">
                  <strong>{org.name}</strong>
                  <span className="org-badge">{org.role}</span>
                </div>
                <small>
                  {org.member_count} member{org.member_count === 1 ? "" : "s"} ·{" "}
                  {org.employee_count} active employee
                  {org.employee_count === 1 ? "" : "s"}
                </small>
              </button>
            ))}
          </div>
        </Panel>
      )}

      {activeOrg && (
        <OrganizationTenantContent
          key={activeOrg.id}
          activeOrg={activeOrg}
          api={api}
          userId={user.id}
          orgsSupported={orgsSupported}
          refreshOrgs={refreshOrgs}
        />
      )}
    </>
  );
}

function ProfessionalProfile({ orgId }: { orgId: string }) {
  const { api } = useSpace();
  const path = `/organizations/${orgId}/setup/hr-profile`;
  const [profile, setProfile] = useState<{
    revision: number;
    designation?: string;
    specialty?: string;
    region?: string;
    experience_years?: number;
    responsibilities?: string;
  } | null>(null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  async function load() {
    setPending(true);
    setMessage("");
    try {
      setProfile(await api(path));
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setPending(false);
    }
  }
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!profile || pending) return;
    const data = new FormData(e.currentTarget);
    setPending(true);
    setMessage("");
    try {
      setProfile(
        await api(
          path,
          {
            ...Object.fromEntries(data),
            revision: profile.revision,
            experience_years: Number(data.get("experience_years")),
          },
          "PUT",
        ),
      );
      setMessage("HR profile saved.");
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setPending(false);
    }
  }
  return (
    <Panel title="My HR profile">
      <p>
        Keep a separate professional profile for this organization. Your role
        and permissions are managed by the organization.
      </p>
      {!profile ? (
        <button disabled={pending} onClick={() => void load()}>
          Open HR profile
        </button>
      ) : (
        <form key={profile.revision} onSubmit={save}>
          <div className="org-inline-form" style={{ flexWrap: "wrap" }}>
            <label>
              Designation
              <input
                required
                name="designation"
                maxLength={120}
                defaultValue={profile.designation}
              />
            </label>
            <label>
              Specialty
              <input
                required
                name="specialty"
                maxLength={120}
                defaultValue={profile.specialty}
              />
            </label>
            <label>
              Region served
              <input
                required
                name="region"
                maxLength={120}
                defaultValue={profile.region}
              />
            </label>
            <label>
              Years in HR
              <input
                required
                name="experience_years"
                type="number"
                min={0}
                max={80}
                defaultValue={profile.experience_years}
              />
            </label>
          </div>
          <label>
            Responsibilities
            <textarea
              required
              name="responsibilities"
              maxLength={1200}
              defaultValue={profile.responsibilities}
            />
          </label>
          <div className="chips">
            <button className="solid" disabled={pending}>
              Save HR profile
            </button>
            <button
              type="button"
              disabled={pending}
              onClick={() => {
                setProfile(null);
                setMessage("");
              }}
            >
              Close
            </button>
          </div>
        </form>
      )}
      <p role="status">{pending ? "Working…" : message}</p>
    </Panel>
  );
}

function DirectoryImport({ refresh }: { refresh: () => Promise<void> }) {
  const { api, activeOrg } = useSpace();
  const [source, setSource] = useState("");
  const [fields, setFields] = useState<string[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [review, setReview] = useState<{
    rows: Record<string, string>[];
    signature: string;
    expires: number;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const path = `/organizations/${activeOrg?.id}/directory-import/`;
  async function read(file: File) {
    setBusy(true);
    setFields([]);
    setReview(null);
    setSource("");
    setMessage("");
    try {
      if (file.size > 200000)
        throw new Error("Choose a CSV file under 200 KB.");
      const source = await file.text();
      const result = await api(path + "preview", { source }, "POST");
      setSource(source);
      setColumns(result.columns);
      setFields(result.fields);
      const defaults: Record<string, string> = {};
      for (const field of result.fields) {
        const col = result.columns.find(
          (c: string) => c.toLowerCase().replaceAll(" ", "_") === field,
        );
        if (col) defaults[field] = col;
      }
      setMapping(defaults);
    } catch (e) {
      setMessage(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function submit() {
    setBusy(true);
    setMessage("");
    try {
      if (!review) {
        setReview(await api(path + "preview", { source, mapping }, "POST"));
        return;
      }
      const { signature, expires } = review;
      const result = await api(
        path + "confirm",
        { source, mapping, signature, expires },
        "POST",
      );
      setFields([]);
      setSource("");
      setReview(null);
      setMessage(`Created ${result.created} directory records.`);
      await refresh();
    } catch (e) {
      setReview(null);
      setMessage(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel title="Import employees">
      <details>
        <summary>Map a CSV file to the directory</summary>
        <p>
          Upload up to 200 employees. Include a name and email for each person.
          The file goes to your organization’s server for validation. Existing
          records stay unchanged. No invitations are sent.
        </p>
        <input
          aria-label="Employee CSV"
          disabled={busy}
          type="file"
          accept=".csv,text/csv"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void read(f);
          }}
        />
        {fields.length > 0 && (
          <>
            <div className="org-inline-form" style={{ flexWrap: "wrap" }}>
              {fields.map((field) => (
                <label key={field}>
                  {field.replaceAll("_", " ")}
                  <select
                    disabled={busy}
                    value={mapping[field] || ""}
                    onChange={(e) => {
                      const next = { ...mapping };
                      if (e.target.value) next[field] = e.target.value;
                      else delete next[field];
                      setMapping(next);
                      setReview(null);
                      setMessage("");
                    }}
                  >
                    <option value="">
                      {["full_name", "email"].includes(field)
                        ? "Choose column"
                        : "Skip"}
                    </option>
                    {columns.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            {review && (
              <div style={{ maxHeight: 320, overflow: "auto" }}>
                <table>
                  <caption>New employee records</caption>
                  <thead>
                    <tr>
                      {Object.keys(mapping).map((k) => (
                        <th key={k}>{k.replaceAll("_", " ")}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {review.rows.map((row) => (
                      <tr key={row.email}>
                        {Object.keys(mapping).map((k) => (
                          <td key={k}>{row[k] || "—"}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <button
              disabled={busy || !mapping.email || !mapping.full_name}
              onClick={() => void submit()}
            >
              {review
                ? `Confirm import of ${review.rows.length} employees`
                : "Preview import"}
            </button>
          </>
        )}
        <p role="status">{busy ? "Processing…" : message}</p>
      </details>
    </Panel>
  );
}

export function EmployeesPage() {
  const { activeOrg, orgsSupported, api, go } = useSpace();
  const [directory, setDirectory] = useState<EmployeeDirectory | null>(null);
  const [q, setQ] = useState("");
  const [department, setDepartment] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [editing, setEditing] = useState<Employee | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const currentOrgId = activeOrg?.id || "";
  const orgIdRef = useRef(currentOrgId);
  orgIdRef.current = currentOrgId;
  const mountedRef = useRef(true);
  const loadReqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      loadReqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    loadReqRef.current += 1;
    setDirectory(null);
    setQ("");
    setDepartment("");
    setStatusFilter("");
    setEditing(null);
    setBusy(false);
    setError("");
    setNotice("");
  }, [currentOrgId]);

  const canEdit = !!activeOrg && isStaffRole(activeOrg.role);

  const loadDirectory = useCallback(async () => {
    if (!currentOrgId || !orgsSupported) {
      setDirectory(null);
      return;
    }
    const targetOrgId = currentOrgId;
    const reqId = ++loadReqRef.current;
    setError("");
    const params = new URLSearchParams();
    if (q.trim()) params.set("q", q.trim());
    if (department) params.set("department", department);
    if (statusFilter) params.set("status", statusFilter);
    try {
      const data = await api(
        `/organizations/${targetOrgId}/employees?${params.toString()}`,
      );
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== loadReqRef.current
      ) {
        return;
      }
      setDirectory(data);
    } catch (e) {
      if (
        !mountedRef.current ||
        orgIdRef.current !== targetOrgId ||
        reqId !== loadReqRef.current
      ) {
        return;
      }
      setError(errorText(e));
    }
  }, [api, currentOrgId, department, orgsSupported, q, statusFilter]);

  useEffect(() => {
    void loadDirectory();
  }, [loadDirectory]);

  async function saveEmployee(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!activeOrg || !editing || editing.organization_id !== activeOrg.id)
      return;
    const targetOrgId = activeOrg.id;
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(
        `/organizations/${targetOrgId}/employees/${editing.id}`,
        {
          full_name: String(form.get("full_name") || "").trim(),
          job_title: String(form.get("job_title") || "").trim() || null,
          department: String(form.get("department") || "").trim() || null,
          location: String(form.get("location") || "").trim() || null,
          employee_code: String(form.get("employee_code") || "").trim() || null,
          status: String(form.get("status") || "active"),
        },
        "PATCH",
      );
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setEditing(null);
      setNotice("Employee record updated.");
      await loadDirectory();
    } catch (err) {
      if (!mountedRef.current || orgIdRef.current !== targetOrgId) return;
      setError(errorText(err));
    } finally {
      if (mountedRef.current && orgIdRef.current === targetOrgId) {
        setBusy(false);
      }
    }
  }

  if (!orgsSupported) {
    return (
      <>
        <h1>Employees</h1>
        <OlderBackendNotice />
      </>
    );
  }

  if (!activeOrg) {
    return (
      <>
        <h1>Employees</h1>
        <Panel title="No active organization">
          <p>
            Create or join an organization to view your tenant-isolated employee
            directory.
          </p>
          <button
            type="button"
            className="solid"
            onClick={() => go("Organization")}
          >
            <Building2 /> Open Organization
          </button>
        </Panel>
      </>
    );
  }

  return (
    <>
      <div className="row">
        <div>
          <h1>Employees</h1>
          <p style={{ margin: "4px 0 0" }}>
            Tenant-isolated directory for <b>{activeOrg.name}</b>.
          </p>
        </div>
        <button type="button" onClick={() => void loadDirectory()}>
          <RefreshCw /> Refresh
        </button>
      </div>

      <Reporting key={"reporting-" + activeOrg.id} />
      <div className="org-stats">
        <div className="box">
          <small>Total directory</small>
          <strong>
            {(directory?.active_count ?? 0) +
              (directory?.on_leave_count ?? 0) +
              (directory?.inactive_count ?? 0)}
          </strong>
        </div>
        <div className="box">
          <small>Active</small>
          <strong>{directory?.active_count ?? 0}</strong>
        </div>
        <div className="box">
          <small>On leave</small>
          <strong>{directory?.on_leave_count ?? 0}</strong>
        </div>
        <div className="box">
          <small>Inactive</small>
          <strong>{directory?.inactive_count ?? 0}</strong>
        </div>
      </div>

      {["owner", "admin"].includes(activeOrg.role) && (
        <DirectoryImport
          key={"import-" + activeOrg.id}
          refresh={loadDirectory}
        />
      )}
      <Panel title="Employee directory">
        <div className="org-inline-form" style={{ marginBottom: 16 }}>
          <label style={{ flex: 2, margin: 0 }}>
            Search
            <div className="org-search-input">
              <Search />
              <input
                aria-label="Search employees"
                placeholder="Name, email, title, or department"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
          </label>
          <label style={{ flex: 1, margin: 0 }}>
            Department
            <select
              aria-label="Filter by department"
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
            >
              <option value="">All departments</option>
              {(directory?.departments || []).map((dept) => (
                <option key={dept} value={dept}>
                  {dept}
                </option>
              ))}
            </select>
          </label>
          <label style={{ flex: 1, margin: 0 }}>
            Status
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All statuses</option>
              <option value="active">active</option>
              <option value="on_leave">on_leave</option>
              <option value="inactive">inactive</option>
            </select>
          </label>
        </div>

        {error && <p role="alert">{error}</p>}
        {notice && (
          <p className="org-success" role="status">
            {notice}
          </p>
        )}

        {!directory || directory.items.length === 0 ? (
          <Empty>
            <Users /> No employees match the current filters.
          </Empty>
        ) : (
          <div className="org-table-wrap">
            <table className="org-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Title</th>
                  <th>Department</th>
                  <th>Role</th>
                  <th>Status</th>
                  {canEdit && <th>Edit</th>}
                </tr>
              </thead>
              <tbody>
                {directory.items.map((emp) => (
                  <tr key={emp.id}>
                    <td>
                      <b>{emp.full_name}</b>
                      <br />
                      <small>{emp.email}</small>
                    </td>
                    <td>{emp.job_title || "—"}</td>
                    <td>{emp.department || "—"}</td>
                    <td>
                      {emp.role ? (
                        <span className="org-badge">{emp.role}</span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      <span
                        className={
                          "org-badge " + (emp.status === "active" ? "ok" : "")
                        }
                      >
                        {emp.status}
                      </span>
                    </td>
                    {canEdit && (
                      <td>
                        <button
                          type="button"
                          className="link"
                          onClick={() => setEditing(emp)}
                        >
                          Edit
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {editing && canEdit && (
        <Panel
          title={`Edit ${editing.full_name}`}
          action={
            <button type="button" onClick={() => setEditing(null)}>
              <X /> Close
            </button>
          }
        >
          <form onSubmit={saveEmployee}>
            <div className="grid">
              <label>
                Full name
                <input
                  name="full_name"
                  required
                  defaultValue={editing.full_name}
                />
              </label>
              <label>
                Job title
                <input
                  name="job_title"
                  maxLength={120}
                  defaultValue={editing.job_title || ""}
                />
              </label>
              <label>
                Department
                <input
                  name="department"
                  maxLength={100}
                  defaultValue={editing.department || ""}
                />
              </label>
              <label>
                Location
                <input
                  name="location"
                  maxLength={160}
                  defaultValue={editing.location || ""}
                />
              </label>
              <label>
                Employee code
                <input
                  name="employee_code"
                  maxLength={40}
                  defaultValue={editing.employee_code || ""}
                />
              </label>
              <label>
                Status
                <select name="status" defaultValue={editing.status}>
                  <option value="active">active</option>
                  <option value="on_leave">on_leave</option>
                  <option value="inactive">inactive</option>
                </select>
              </label>
            </div>
            <button className="solid" disabled={busy}>
              {busy ? "Saving…" : "Save employee"}
            </button>
          </form>
        </Panel>
      )}

      {canEdit && (
        <OrgixAiActionsPanel
          key={activeOrg.id}
          onChanged={() => void loadDirectory()}
        />
      )}
    </>
  );
}
