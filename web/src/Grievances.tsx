import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type GrievanceMsg = {
  id: string;
  sender_role: "reporter" | "hr";
  body: string;
  created_at: string;
};
type Grievance = {
  id: string;
  case_number: string;
  category: string;
  severity: string;
  status: string;
  subject: string;
  description: string;
  is_anonymous: boolean;
  reporter_name: string;
  resolution_note: string | null;
  assigned_hr_user_id?: string | null;
  assigned_hr_name?: string | null;
  internal_notes?: string | null;
  revision: number;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  messages?: GrievanceMsg[];
  tracking_token?: string;
};
type HrStaff = { id: string; name: string; role: string };
type ListPayload = {
  staff: boolean;
  categories: string[];
  severities: string[];
  hr_staff: HrStaff[];
  items: Grievance[];
};

const CAT_LABELS: Record<string, string> = {
  harassment: "Harassment",
  discrimination: "Discrimination",
  ethics: "Ethics & Integrity",
  workplace_safety: "Workplace Safety",
  compensation: "Compensation",
  manager_conduct: "Manager Conduct",
  policy_violation: "Policy Violation",
  other: "Other",
};

const STATUS_LABELS: Record<string, string> = {
  submitted: "Submitted",
  under_review: "Under review",
  resolved: "Resolved",
  closed: "Closed",
};

export default function Grievances() {
  const { activeOrg, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/grievances";

  const [data, setData] = useState<ListPayload | null>(null);
  const [tab, setTab] = useState<"cases" | "submit" | "track">("cases");
  const [selected, setSelected] = useState<Grievance | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Submit form
  const [category, setCategory] = useState("ethics");
  const [severity, setSeverity] = useState("medium");
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [isAnonymous, setIsAnonymous] = useState(false);
  const [receipt, setReceipt] = useState<{ case_number: string; tracking_token: string } | null>(null);

  // Anonymous tracker
  const [trackNumber, setTrackNumber] = useState("");
  const [trackToken, setTrackToken] = useState("");
  const [trackReply, setTrackReply] = useState("");
  const [tracked, setTracked] = useState<Grievance | null>(null);

  // HR triage & reply
  const [triageStatus, setTriageStatus] = useState("under_review");
  const [triageAssignee, setTriageAssignee] = useState("");
  const [internalNotes, setInternalNotes] = useState("");
  const [resolutionNote, setResolutionNote] = useState("");
  const [replyBody, setReplyBody] = useState("");

  const load = useCallback(async () => {
    if (!activeOrg?.id) return;
    const res = (await api(basePath)) as ListPayload;
    setData(res);
  }, [activeOrg?.id, api, basePath]);

  useEffect(() => {
    if (!activeOrg?.id) {
      setData(null);
      return;
    }
    let live = true;
    setError("");
    api(basePath)
      .then((res) => {
        if (live) setData(res as ListPayload);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [activeOrg?.id, api, basePath]);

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

  async function openCase(item: Grievance) {
    await run(async () => {
      const full = (await api(basePath + "/" + item.id)) as Grievance;
      setSelected(full);
      setTriageStatus(full.status);
      setTriageAssignee(full.assigned_hr_user_id ?? "");
      setInternalNotes(full.internal_notes ?? "");
      setResolutionNote(full.resolution_note ?? "");
      setReplyBody("");
    });
  }

  function submitCase(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      const created = (await api(basePath, {
        category,
        severity,
        subject: subject.trim(),
        description: description.trim(),
        is_anonymous: isAnonymous,
      })) as Grievance;
      setSubject("");
      setDescription("");
      setIsAnonymous(false);
      await load();
      if (created.tracking_token) {
        setReceipt({ case_number: created.case_number, tracking_token: created.tracking_token });
        setNotice("Anonymous case submitted. Save your tracking token immediately—it is shown only once.");
      } else {
        setReceipt(null);
        setTab("cases");
        setNotice(`Case ${created.case_number} submitted.`);
      }
    });
  }

  if (!activeOrg) {
    return (
      <Panel title="Confidential Grievances">
        <p>Select or create an organization to access confidential workplace relations.</p>
      </Panel>
    );
  }

  return (
    <Panel
      title="Confidential Grievances"
      action={
        <div className="leave-bar">
          <button disabled={busy} onClick={() => void run(load)}>
            Refresh
          </button>
        </div>
      }
    >
      <div className="leave-bar" role="tablist" style={{ marginBottom: 12 }}>
        <button className={tab === "cases" ? "solid" : ""} onClick={() => setTab("cases")}>
          {data?.staff ? "Case queue" : "My cases"}
        </button>
        <button className={tab === "submit" ? "solid" : ""} onClick={() => { setTab("submit"); setReceipt(null); }}>
          Report concern
        </button>
        <button className={tab === "track" ? "solid" : ""} onClick={() => setTab("track")}>
          Track anonymous case
        </button>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {tab === "submit" && (
        <form className="rec-form" onSubmit={submitCase}>
          {receipt && (
            <div className="org-plan-card" style={{ marginBottom: 12 }}>
              <strong>Save this anonymous tracking receipt (shown once)</strong>
              <p>Case number: <code>{receipt.case_number}</code></p>
              <p>Tracking token: <code>{receipt.tracking_token}</code></p>
              <small>Veymant does not store your user account on anonymous submissions.</small>
            </div>
          )}
          <div className="rec-form-grid">
            <label>
              Category
              <select value={category} onChange={(e) => setCategory(e.target.value)}>
                {(data?.categories ?? Object.keys(CAT_LABELS)).map((c) => (
                  <option key={c} value={c}>{CAT_LABELS[c] ?? c}</option>
                ))}
              </select>
            </label>
            <label>
              Severity
              <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
                {(data?.severities ?? ["low", "medium", "high", "critical"]).map((s) => (
                  <option key={s} value={s}>{s.toUpperCase()}</option>
                ))}
              </select>
            </label>
          </div>
          <label>
            Subject
            <input
              required
              minLength={4}
              maxLength={160}
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              placeholder="Concise summary of the concern"
            />
          </label>
          <label>
            Details
            <textarea
              required
              rows={5}
              minLength={10}
              maxLength={6000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Provide dates, context, and any relevant facts."
            />
          </label>
          <label className="line" style={{ gap: 8, cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={isAnonymous}
              onChange={(e) => setIsAnonymous(e.target.checked)}
            />
            <span>Submit anonymously (your identity is not stored in the database)</span>
          </label>
          <button className="solid" disabled={busy}>
            Submit confidential report
          </button>
        </form>
      )}

      {tab === "track" && (
        <form
          className="rec-form"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async () => {
              const res = (await api(basePath + "/track", {
                case_number: trackNumber.trim().toUpperCase(),
                tracking_token: trackToken.trim(),
                ...(trackReply.trim() ? { reply: trackReply.trim() } : {}),
              })) as Grievance;
              setTracked(res);
              setTrackReply("");
            });
          }}
        >
          <div className="rec-form-grid">
            <label>
              Case number
              <input required value={trackNumber} onChange={(e) => setTrackNumber(e.target.value)} placeholder="GRV-..." />
            </label>
            <label>
              Tracking token
              <input required value={trackToken} onChange={(e) => setTrackToken(e.target.value)} placeholder="Paste saved token" />
            </label>
          </div>
          <label>
            Optional anonymous reply
            <textarea rows={2} value={trackReply} onChange={(e) => setTrackReply(e.target.value)} placeholder="Add follow-up info for HR" />
          </label>
          <button className="solid" disabled={busy}>Check status / send reply</button>
          {tracked && (
            <div className="org-plan-card" style={{ marginTop: 12 }}>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <strong>{tracked.case_number} · {tracked.subject}</strong>
                <span className="org-badge">{STATUS_LABELS[tracked.status] ?? tracked.status}</span>
                <span className="org-badge">{tracked.severity.toUpperCase()}</span>
              </div>
              <p>{tracked.description}</p>
              {tracked.resolution_note && <p><b>Resolution:</b> {tracked.resolution_note}</p>}
              {(tracked.messages ?? []).map((m) => (
                <article className="leave-entry" key={m.id}>
                  <div>
                    <small><b>{m.sender_role === "hr" ? "HR Investigator" : "Reporter"}</b> · {new Date(m.created_at).toLocaleString()}</small>
                    <p style={{ margin: "4px 0 0" }}>{m.body}</p>
                  </div>
                </article>
              ))}
            </div>
          )}
        </form>
      )}

      {tab === "cases" && (
        <>
          {selected && (
            <section className="org-plan-card" style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <div>
                  <strong>{selected.case_number} · {selected.subject}</strong>
                  <div>
                    <small>
                      {CAT_LABELS[selected.category] ?? selected.category} · {selected.severity.toUpperCase()} ·{" "}
                      {STATUS_LABELS[selected.status] ?? selected.status} · Reporter: {selected.reporter_name}
                    </small>
                  </div>
                </div>
                <button onClick={() => setSelected(null)}>Close</button>
              </div>
              <p style={{ whiteSpace: "pre-wrap" }}>{selected.description}</p>
              {selected.resolution_note && <p><b>Resolution:</b> {selected.resolution_note}</p>}

              {"internal_notes" in selected && data?.staff && (
                <form
                  className="rec-form"
                  style={{ marginTop: 10 }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    void run(async () => {
                      const upd = (await api(
                        basePath + "/" + selected.id,
                        {
                          expected_revision: selected.revision,
                          status: triageStatus,
                          severity: selected.severity,
                          assigned_hr_user_id: triageAssignee || null,
                          internal_notes: internalNotes.trim() || null,
                          resolution_note: resolutionNote.trim() || null,
                        },
                        "PATCH",
                      )) as Grievance;
                      setSelected(upd);
                      await load();
                      setNotice("Case updated.");
                    });
                  }}
                >
                  <div className="rec-form-grid">
                    <label>
                      Status
                      <select value={triageStatus} onChange={(e) => setTriageStatus(e.target.value)}>
                        <option value="submitted">Submitted</option>
                        <option value="under_review">Under review</option>
                        <option value="resolved">Resolved</option>
                        <option value="closed">Closed</option>
                      </select>
                    </label>
                    <label>
                      Assigned HR investigator
                      <select value={triageAssignee} onChange={(e) => setTriageAssignee(e.target.value)}>
                        <option value="">Unassigned</option>
                        {data.hr_staff.map((h) => (
                          <option key={h.id} value={h.id}>{h.name} ({h.role})</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label>
                    Confidential internal notes (HR only)
                    <textarea rows={3} value={internalNotes} onChange={(e) => setInternalNotes(e.target.value)} />
                  </label>
                  <label>
                    Resolution note (visible to reporter)
                    <textarea rows={2} value={resolutionNote} onChange={(e) => setResolutionNote(e.target.value)} />
                  </label>
                  <button className="solid" disabled={busy}>Save triage update</button>
                </form>
              )}

              <hr style={{ margin: "12px 0", borderColor: "var(--line)" }} />
              <h4>Private thread ({selected.messages?.length ?? 0})</h4>
              {(selected.messages ?? []).map((m) => (
                <article className="leave-entry" key={m.id}>
                  <div>
                    <small><b>{m.sender_role === "hr" ? "HR Investigator" : "Reporter"}</b> · {new Date(m.created_at).toLocaleString()}</small>
                    <p style={{ margin: "4px 0 0" }}>{m.body}</p>
                  </div>
                </article>
              ))}
              <form
                className="rec-form"
                style={{ marginTop: 8 }}
                onSubmit={(e) => {
                  e.preventDefault();
                  void run(async () => {
                    await api(basePath + "/" + selected.id + "/messages", { body: replyBody.trim() });
                    setReplyBody("");
                    const full = (await api(basePath + "/" + selected.id)) as Grievance;
                    setSelected(full);
                    setNotice("Reply posted.");
                  });
                }}
              >
                <label>
                  Post confidential message
                  <textarea required minLength={2} rows={2} value={replyBody} onChange={(e) => setReplyBody(e.target.value)} />
                </label>
                <button className="solid" disabled={busy}>Send reply</button>
              </form>
            </section>
          )}

          {data && !data.items.length && <p>No grievance cases found.</p>}
          {data?.items.map((item) => (
            <article className="leave-entry" key={item.id}>
              <div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <b>{item.case_number} · {item.subject}</b>
                  <span className="org-badge">{CAT_LABELS[item.category] ?? item.category}</span>
                  <span className="org-badge">{item.severity.toUpperCase()}</span>
                  <span className="org-badge">{STATUS_LABELS[item.status] ?? item.status}</span>
                  {item.is_anonymous && <span className="org-badge">Anonymous</span>}
                </div>
                <small>
                  Reporter: {item.reporter_name}
                  {item.assigned_hr_name ? ` · Assigned: ${item.assigned_hr_name}` : ""}
                  {" · "}{new Date(item.created_at).toLocaleString()}
                </small>
              </div>
              <button disabled={busy} onClick={() => void openCase(item)}>Open case</button>
            </article>
          ))}
        </>
      )}
    </Panel>
  );
}
