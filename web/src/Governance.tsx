import { API_ORIGIN } from "./apiOrigin";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Policy = {
  configured: boolean;
  audit_log_days: number;
  meeting_transcript_days: number;
  grievance_closed_days: number;
  onboarding_completed_days: number;
  updated_at: string | null;
};
type Preview = {
  audit_logs_eligible: number;
  meeting_transcripts_eligible: number;
  closed_grievances_eligible: number;
  completed_onboarding_eligible: number;
  evaluated_at: string;
};
type Controls = {
  revision: number;
  meeting_planning: boolean;
  transcript_processing: boolean;
  invite_planning: boolean;
};
type Summary = {
  provider?: { name: string; model: string; configured: boolean };
  automation?: Controls;
  members_active: number;
  staff_active: number;
  employees_active: number;
  vault_documents: number;
  grievances_anonymous: number;
  audit_events_total: number;
  retention_configured: boolean;
  retention: Policy;
};

export default function Governance() {
  const { activeOrg, api, token } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/governance";
  const [summary, setSummary] = useState<Summary | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [auditDays, setAuditDays] = useState(365);
  const [transcriptDays, setTranscriptDays] = useState(180);
  const [grievanceDays, setGrievanceDays] = useState(730);
  const [onboardingDays, setOnboardingDays] = useState(365);
  const [filterAction, setFilterAction] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const isAdmin = activeOrg?.role === "owner" || activeOrg?.role === "admin";

  const load = useCallback(async () => {
    if (!activeOrg?.id || !isAdmin) return;
    const [s, r] = await Promise.all([
      api(basePath + "/security-summary") as Promise<Summary>,
      api(basePath + "/retention") as Promise<{
        policy: Policy;
        preview: Preview;
      }>,
    ]);
    setSummary(s);
    setPreview(r.preview);
    setAuditDays(r.policy.audit_log_days);
    setTranscriptDays(r.policy.meeting_transcript_days);
    setGrievanceDays(r.policy.grievance_closed_days);
    setOnboardingDays(r.policy.onboarding_completed_days);
  }, [activeOrg?.id, api, basePath, isAdmin]);

  useEffect(() => {
    if (!activeOrg?.id || !isAdmin) {
      setSummary(null);
      setPreview(null);
      return;
    }
    let live = true;
    void load().catch((e) => {
      if (live) setError(errorText(e));
    });
    return () => {
      live = false;
    };
  }, [activeOrg?.id, isAdmin, load]);

  async function run(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function saveRetention(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const res = (await api(
        basePath + "/retention",
        {
          audit_log_days: Number(auditDays),
          meeting_transcript_days: Number(transcriptDays),
          grievance_closed_days: Number(grievanceDays),
          onboarding_completed_days: Number(onboardingDays),
        },
        "PUT",
      )) as { policy: Policy; preview: Preview };
      setPreview(res.preview);
      setNotice("Retention policy saved.");
      await load();
    });
  }

  async function downloadExport(format: "csv" | "json") {
    const apiBase = API_ORIGIN;
    const qs = new URLSearchParams({ format, limit: "1000" });
    if (filterAction.trim()) qs.set("action", filterAction.trim());
    const resp = await fetch(
      `${apiBase}/api/v1${basePath}/audit-export?${qs.toString()}`,
      {
        headers: { Authorization: `Bearer ${token}` },
      },
    );
    if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `veymant-audit-logs.${format}`;
    a.click();
    URL.revokeObjectURL(url);
    setNotice(`Exported redacted audit logs (${format.toUpperCase()}).`);
  }

  if (!activeOrg) {
    return (
      <Panel title="Enterprise Governance">
        <p>
          Select an organization to manage security posture, audit exports, and
          data retention.
        </p>
      </Panel>
    );
  }

  if (!isAdmin) {
    return (
      <Panel title="Enterprise Governance">
        <p>
          Organization owner or admin access is required to manage audit exports
          and retention policies.
        </p>
      </Panel>
    );
  }

  return (
    <Panel
      title="Enterprise Governance"
      action={
        <button disabled={busy} onClick={() => void run(load)}>
          Refresh
        </button>
      }
    >
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}

      {summary && (
        <div className="rec-form-grid" style={{ marginBottom: 16 }}>
          <div className="org-plan-card">
            <small>Active members</small>
            <b>{summary.members_active}</b>
          </div>
          <div className="org-plan-card">
            <small>HR / Admin staff</small>
            <b>{summary.staff_active}</b>
          </div>
          <div className="org-plan-card">
            <small>Vault documents</small>
            <b>{summary.vault_documents}</b>
          </div>
          <div className="org-plan-card">
            <small>Audit events</small>
            <b>{summary.audit_events_total}</b>
          </div>
          <div className="org-plan-card">
            <small>Anonymous cases</small>
            <b>{summary.grievances_anonymous}</b>
          </div>
          <div className="org-plan-card">
            <small>Retention policy</small>
            <b>{summary.retention_configured ? "Configured" : "Default"}</b>
          </div>
        </div>
      )}

      <section className="org-plan-card" style={{ marginBottom: 16 }}>
        {summary?.automation && summary.provider && (
          <form
            className="rec-form"
            key={summary.automation.revision}
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              const revision = summary.automation!.revision;
              void run(async () => {
                const automation = await api(
                  basePath + "/automation",
                  {
                    revision,
                    meeting_planning: form.has("meeting_planning"),
                    transcript_processing: form.has("transcript_processing"),
                    invite_planning: form.has("invite_planning"),
                  },
                  "PUT",
                );
                setSummary({ ...summary, automation });
                setNotice("Automation permissions saved.");
              });
            }}
          >
            <h3>Automation controls</h3>
            {["openai", "local"].includes(summary.provider.name) &&
              summary.provider.configured && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void run(async () => {
                      const probe = await api(basePath + "/provider-check", {});
                      setNotice(
                        "Model catalog accessible at " +
                          new Date(probe.checked_at).toLocaleString() +
                          ". This checks model access only.",
                      );
                    })
                  }
                >
                  Check model access
                </button>
              )}
            <small>
              {summary.provider.name} / {summary.provider.model} /{" "}
              {summary.provider.configured
                ? "Key configured, connection unverified"
                : "Provider key missing"}
            </small>
            <label>
              <input
                type="checkbox"
                name="invite_planning"
                defaultChecked={summary.automation.invite_planning}
              />{" "}
              Allow invitation plans and human-confirmed execution
            </label>
            <label>
              <input
                type="checkbox"
                name="meeting_planning"
                defaultChecked={summary.automation.meeting_planning}
              />{" "}
              Allow sending scheduling instructions, matched employee details
              and matching meeting titles and times to the AI provider
            </label>
            <label>
              <input
                type="checkbox"
                name="transcript_processing"
                defaultChecked={summary.automation.transcript_processing}
              />{" "}
              Allow sending consented meeting transcripts and participant
              details to the AI provider for minutes
            </label>
            <small>
              Turning off invitation plans also blocks pending confirmations.
              Manual meeting scheduling remains available.
            </small>
            <button disabled={busy} className="solid">
              Save automation permissions
            </button>
          </form>
        )}
      </section>
      <section className="org-plan-card">
        <h3>Redacted Audit Log Export</h3>
        <p>
          <small>
            Exports automatically redact private meeting metadata for
            unauthorized viewers and neutralize CSV formulas.
          </small>
        </p>
        <div className="leave-bar" style={{ marginTop: 8, flexWrap: "wrap" }}>
          <input
            placeholder="Filter action (e.g., document., meeting.)"
            value={filterAction}
            onChange={(e) => setFilterAction(e.target.value)}
            style={{ minWidth: 240 }}
          />
          <button
            className="solid"
            disabled={busy}
            onClick={() => void run(() => downloadExport("csv"))}
          >
            Export CSV
          </button>
          <button
            disabled={busy}
            onClick={() => void run(() => downloadExport("json"))}
          >
            Export JSON
          </button>
        </div>
      </section>

      <form className="rec-form" onSubmit={saveRetention}>
        <h3>Data Retention Policy (days)</h3>
        <div className="rec-form-grid">
          <label>
            Audit logs (30–3650)
            <input
              type="number"
              min={30}
              max={3650}
              value={auditDays}
              onChange={(e) => setAuditDays(Number(e.target.value))}
            />
          </label>
          <label>
            Meeting transcripts (7–3650)
            <input
              type="number"
              min={7}
              max={3650}
              value={transcriptDays}
              onChange={(e) => setTranscriptDays(Number(e.target.value))}
            />
          </label>
          <label>
            Closed grievances (30–3650)
            <input
              type="number"
              min={30}
              max={3650}
              value={grievanceDays}
              onChange={(e) => setGrievanceDays(Number(e.target.value))}
            />
          </label>
          <label>
            Completed onboarding (30–3650)
            <input
              type="number"
              min={30}
              max={3650}
              value={onboardingDays}
              onChange={(e) => setOnboardingDays(Number(e.target.value))}
            />
          </label>
        </div>
        <button className="solid" disabled={busy}>
          Save retention policy
        </button>
      </form>

      {preview && (
        <section className="org-plan-card" style={{ marginTop: 14 }}>
          <b>Dry-Run Retention Preview</b>
          <small style={{ display: "block", marginTop: 4 }}>
            Eligible older records (no records are automatically deleted):{" "}
            {preview.audit_logs_eligible} audit logs ·{" "}
            {preview.meeting_transcripts_eligible} transcripts ·{" "}
            {preview.closed_grievances_eligible} closed grievances ·{" "}
            {preview.completed_onboarding_eligible} onboarding plans.
          </small>
        </section>
      )}
    </Panel>
  );
}
