import { useCallback, useEffect, useRef, useState } from "react";
import { Panel, useSpace, errorText } from "./shared";

type AffectedOrg = { id: string; name: string };
type DeleteImpact = {
  solo_organizations: AffectedOrg[];
  blocked_organizations: AffectedOrg[];
};

export function Settings() {
  const { save, local, logout, api, clear, removeLocal, orgsSupported, orgs } =
    useSpace();
  const [error, set] = useState(""),
    [busy, wait] = useState(false);
  const [impact, setImpact] = useState<DeleteImpact | null>(null);
  const [impactLoaded, setImpactLoaded] = useState(false);
  const [impactUnavailable, setImpactUnavailable] = useState(false);
  const [impactError, setImpactError] = useState("");
  const [ackSoloOrgs, setAckSoloOrgs] = useState(false);
  const impactReqRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadImpact = useCallback(async () => {
    if (!orgsSupported) {
      setImpact({ solo_organizations: [], blocked_organizations: [] });
      setImpactLoaded(true);
      setImpactUnavailable(false);
      setImpactError("");
      setAckSoloOrgs(false);
      return;
    }
    const reqId = ++impactReqRef.current;
    setImpactError("");
    setImpactUnavailable(false);
    setAckSoloOrgs(false);
    try {
      const data = (await api("/workspace/delete-account/impact")) as DeleteImpact;
      if (!mountedRef.current || reqId !== impactReqRef.current) return;
      setImpact({
        solo_organizations: Array.isArray(data?.solo_organizations)
          ? data.solo_organizations
          : [],
        blocked_organizations: Array.isArray(data?.blocked_organizations)
          ? data.blocked_organizations
          : [],
      });
      setImpactLoaded(true);
    } catch (e) {
      if (!mountedRef.current || reqId !== impactReqRef.current) return;
      const status =
        e && typeof e === "object" && "status" in e
          ? Number((e as { status: unknown }).status)
          : 0;
      if (status === 404 || status === 405) {
        setImpactUnavailable(true);
        setImpact({ solo_organizations: [], blocked_organizations: [] });
      } else {
        setImpactError(errorText(e));
        setImpact(null);
      }
      setImpactLoaded(true);
    }
  }, [api, orgsSupported]);

  useEffect(() => {
    void loadImpact();
  }, [loadImpact, orgs.length]);

  const soloOrgs = impact?.solo_organizations || [];
  const blockedOrgs = impact?.blocked_organizations || [];
  const soloNames = soloOrgs.map((o) => o.name).join(", ");
  const blockedNames = blockedOrgs.map((o) => o.name).join(", ");

  async function submit(e: React.FormEvent<HTMLFormElement>, remove = false) {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const body: Record<string, unknown> = Object.fromEntries(formData);
    if (remove) {
      if (blockedOrgs.length > 0) {
        set(
          `Transfer ownership or remove other members from ${blockedNames} before deleting your account.`,
        );
        return;
      }
      if (!impactLoaded || (!impact && !impactUnavailable)) {
        set("Unable to verify affected organizations. Retry before deleting your account.");
        return;
      }
      if (soloOrgs.length > 0 && !ackSoloOrgs) {
        set(
          `Confirm that deleting your account will permanently delete: ${soloNames}.`,
        );
        return;
      }
      const confirmMsg =
        soloOrgs.length > 0
          ? `Permanently delete your account, profile, applications, interviews, AND the following solo organization(s) including all employee history, recruitment records, scorecards, leave, attendance, and meeting records, invitations, AI action plans, and audit logs?\n\n${soloOrgs.map((o) => `• ${o.name}`).join("\n")}\n\nThis cannot be undone.`
          : "Permanently delete this account, profile, applications and interviews? This cannot be undone.";
      if (!confirm(confirmMsg)) return;
      body.confirm_delete_organization_ids = soloOrgs.map((o) => o.id);
    }
    wait(true);
    set("");
    try {
      await api(
        remove ? "/workspace/delete-account" : "/auth/change-password",
        body,
      );
      if (remove)
        await removeLocal().catch(() =>
          alert("Clear site data to remove local files."),
        );
      clear();
    } catch (e) {
      set(errorText(e));
      if (remove) {
        void loadImpact();
      }
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <div className="row">
        <h1>Settings</h1>
        <button onClick={logout}>Log out</button>
      </div>
      <Panel title="Preferences">
        {(["dark", "alerts"] as const).map((k) => (
          <label className="line" key={k}>
            <input
              type="checkbox"
              checked={local[k]}
              onChange={() => save({ [k]: !local[k] })}
            />
            {k === "dark" ? "Dark theme" : "In-app activity notifications"}
          </label>
        ))}
      </Panel>
      <div className="grid">
        <Panel title="Security">
          <form onSubmit={(e) => submit(e)}>
            <label>
              Current password
              <input name="old_password" type="password" required />
            </label>
            <label>
              New password
              <input
                name="new_password"
                type="password"
                required
                minLength={8}
              />
            </label>
            <button className="solid" disabled={busy}>
              Change password and sign out
            </button>
          </form>
        </Panel>
        <Panel title="Delete account">
          <p>
            Permanently removes your account, profile, applications, related interviews,
            scorecards and this browser’s workspace. Other organizations keep feedback
            you submitted as an interviewer without your account link. Your pending
            interviewer assignments are cancelled. Clear local data on other devices separately.
          </p>
          {impactError && (
            <p role="alert">
              Could not check organization deletion impact: {impactError}{" "}
              <button type="button" className="link" onClick={() => void loadImpact()}>
                Retry
              </button>
            </p>
          )}
          {blockedOrgs.length > 0 && (
            <div className="org-plan-card" role="alert">
              <strong>Account deletion blocked</strong>
              <p>
                You are the last active owner of <b>{blockedNames}</b>. Transfer
                ownership or remove other active members before deleting your
                account.
              </p>
            </div>
          )}
          {soloOrgs.length > 0 && (
            <div className="org-plan-card" role="region" aria-label="Affected organizations">
              <strong>Organizations that will be permanently deleted</strong>
              <p>
                Deleting your account will permanently erase{" "}
                <b>{soloNames}</b>, including all employee history, recruitment records, scorecards, leave, attendance, and meeting records, invitations,
                AI action plans, and audit logs.
              </p>
              <ul>
                {soloOrgs.map((org) => (
                  <li key={org.id}>{org.name}</li>
                ))}
              </ul>
              <label className="line">
                <input
                  type="checkbox"
                  checked={ackSoloOrgs}
                  onChange={(e) => setAckSoloOrgs(e.target.checked)}
                />
                I understand that {soloNames} and all associated records will be
                permanently deleted.
              </label>
            </div>
          )}
          <form onSubmit={(e) => submit(e, true)}>
            <label>
              Confirm password
              <input name="password" required type="password" />
            </label>
            <button
              className="danger"
              disabled={
                busy ||
                !impactLoaded ||
                (!impact && !impactUnavailable) ||
                blockedOrgs.length > 0 ||
                (soloOrgs.length > 0 && !ackSoloOrgs)
              }
            >
              Delete account
            </button>
          </form>
        </Panel>
      </div>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
export function Analytics() {
  const { activeOrg, orgsSupported, api, profile, local, go } = useSpace();
  const [summary, setSummary] = useState<import("./shared").OrgSummary | null>(
    null,
  );
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const reqRef = useRef(0);

  useEffect(() => {
    const reqId = ++reqRef.current;
    setSummary(null);
    setErr("");
    if (!activeOrg || !orgsSupported) {
      setLoading(false);
      return;
    }
    const targetOrgId = activeOrg.id;
    let alive = true;
    setLoading(true);
    api(`/organizations/${targetOrgId}/summary`)
      .then((data) => {
        if (alive && reqId === reqRef.current) setSummary(data);
      })
      .catch((e) => {
        if (alive && reqId === reqRef.current) setErr(errorText(e));
      })
      .finally(() => {
        if (alive && reqId === reqRef.current) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [activeOrg?.id, orgsSupported, api]);

  const roleEntries = Object.entries(summary?.role_counts || {});
  const maxRole = Math.max(1, ...roleEntries.map(([, n]) => n));
  const empBars = summary
    ? [
        ["Active", summary.active_employees],
        ["On leave", summary.on_leave_employees],
        ["Inactive", summary.inactive_employees],
      ]
    : [];
  const maxEmp = Math.max(1, ...empBars.map(([, n]) => Number(n)));

  return (
    <>
      <div className="row">
        <div>
          <h1>Analytics</h1>
          <p style={{ margin: "4px 0 0" }}>
            {activeOrg && orgsSupported
              ? `Live server-backed metrics for ${activeOrg.name}`
              : "Personal workspace counts (no organization selected)"}
          </p>
        </div>
        {!activeOrg && orgsSupported && (
          <button
            type="button"
            className="solid"
            onClick={() => go("Organization")}
          >
            Open Organization
          </button>
        )}
      </div>

      {err && <p role="alert">{err}</p>}

      {activeOrg && orgsSupported ? (
        loading && !summary ? (
          <div className="skeleton">Loading metrics…</div>
        ) : summary ? (
          <>
            <div className="org-stats">
              <div className="box">
                <small>Total employees</small>
                <strong>{summary.total_employees}</strong>
              </div>
              <div className="box">
                <small>Active members</small>
                <strong>{summary.active_members}</strong>
              </div>
              <div className="box">
                <small>Departments</small>
                <strong>{summary.departments_count}</strong>
              </div>
              {summary.pending_invitations !== null && (
                <div className="box">
                  <small>Pending invites</small>
                  <strong>{summary.pending_invitations}</strong>
                </div>
              )}
              {summary.pending_ai_actions !== null && (
                <div className="box">
                  <small>Pending AI plans</small>
                  <strong>{summary.pending_ai_actions}</strong>
                </div>
              )}
              {summary.recent_audit_events !== null && (
                <div className="box">
                  <small>Audit events</small>
                  <strong>{summary.recent_audit_events}</strong>
                </div>
              )}
            </div>
            <div className="grid">
              <Panel title="Employee status breakdown">
                {empBars.map(([label, count]) => (
                  <div className="org-bar-row" key={String(label)}>
                    <span>{label}</span>
                    <div className="org-bar-track">
                      <i
                        style={{
                          width: `${(Number(count) * 100) / maxEmp}%`,
                        }}
                      />
                    </div>
                    <b>{count}</b>
                  </div>
                ))}
              </Panel>
              <Panel title="Members by role">
                {roleEntries.length === 0 ? (
                  <p>No active members recorded.</p>
                ) : (
                  roleEntries.map(([role, count]) => (
                    <div className="org-bar-row" key={role}>
                      <span>{role}</span>
                      <div className="org-bar-track">
                        <i
                          style={{
                            width: `${(Number(count) * 100) / maxRole}%`,
                          }}
                        />
                      </div>
                      <b>{count}</b>
                    </div>
                  ))
                )}
              </Panel>
            </div>
          </>
        ) : null
      ) : (
        <div className="org-stats">
          <div className="box">
            <small>Candidate skills (server)</small>
            <strong>{profile.skills.length}</strong>
          </div>
          <div className="box">
            <small>Experience years (server)</small>
            <strong>{profile.experience_years}</strong>
          </div>
          <div className="box">
            <small>Local documents (browser)</small>
            <strong>{local.docs.length}</strong>
          </div>
          <div className="box">
            <small>Local chats (browser)</small>
            <strong>{local.chats.length}</strong>
          </div>
        </div>
      )}
    </>
  );
}
