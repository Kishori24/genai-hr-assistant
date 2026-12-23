import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Task = {
  id: string;
  title: string;
  owner_role: "hr" | "employee" | "manager";
  status: "open" | "in_progress" | "completed";
  due_date: string | null;
  revision: number;
};
type Plan = {
  id: string;
  employee_id: string;
  employee_name: string;
  title: string;
  start_date: string | null;
  status: "active" | "completed";
  completed_tasks: number;
  total_tasks: number;
  tasks: Task[];
};
type Payload = {
  staff: boolean;
  people: { id: string; name: string }[];
  items: Plan[];
};

export default function Onboarding() {
  const { activeOrg, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/onboarding";
  const [data, setData] = useState<Payload | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [empId, setEmpId] = useState("");
  const [title, setTitle] = useState("New Hire Onboarding");
  const [startDate, setStartDate] = useState(new Date().toISOString().slice(0, 10));
  const [defaults, setDefaults] = useState(true);
  const [taskDraft, setTaskDraft] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    if (!activeOrg?.id) return;
    setData((await api(basePath)) as Payload);
  }, [activeOrg?.id, api, basePath]);

  useEffect(() => {
    if (!activeOrg?.id) { setData(null); return; }
    let live = true;
    api(basePath)
      .then((res) => { if (live) setData(res as Payload); })
      .catch((e) => { if (live) setError(errorText(e)); });
    return () => { live = false; };
  }, [activeOrg?.id, api, basePath]);

  async function run(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try { await fn(); }
    catch (e) { setError(errorText(e)); }
    finally { setBusy(false); }
  }

  function create(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await api(basePath, {
        employee_id: empId,
        title: title.trim(),
        start_date: startDate || null,
        include_defaults: defaults,
      });
      await load();
      setNotice("Onboarding checklist created.");
    });
  }

  if (!activeOrg) {
    return (
      <Panel title="Onboarding Checklists">
        <p>Select or create an organization to manage employee onboarding.</p>
      </Panel>
    );
  }

  return (
    <Panel title="Onboarding Checklists" action={<button disabled={busy} onClick={() => void run(load)}>Refresh</button>}>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {data?.staff && (
        <form className="rec-form" onSubmit={create} style={{ marginBottom: 16 }}>
          <div className="rec-form-grid">
            <label>
              Employee
              <select required value={empId} onChange={(e) => setEmpId(e.target.value)}>
                <option value="">Select employee</option>
                {data.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <label>
              Plan title
              <input required minLength={2} maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label>
              Start date
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </label>
          </div>
          <label className="line" style={{ gap: 8 }}>
            <input type="checkbox" checked={defaults} onChange={(e) => setDefaults(e.target.checked)} />
            <span>Include 5 standard HR onboarding starter tasks</span>
          </label>
          <button className="solid" disabled={busy || !empId}>Create checklist</button>
        </form>
      )}

      {data && !data.items.length && <p>No onboarding checklists yet.</p>}
      {data?.items.map((plan) => (
        <section className="org-plan-card" key={plan.id} style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <div>
              <strong>{plan.title} · {plan.employee_name}</strong>
              <div>
                <small>
                  {plan.completed_tasks}/{plan.total_tasks} completed · Status: {plan.status.toUpperCase()}
                  {plan.start_date ? ` · Start: ${plan.start_date}` : ""}
                </small>
              </div>
            </div>
            {data.staff && (
              <button disabled={busy} onClick={() => void run(async () => { await api(basePath + "/" + plan.id, undefined, "DELETE"); await load(); })}>
                Delete
              </button>
            )}
          </div>
          {plan.tasks.map((t) => {
            const canEdit = data.staff || t.owner_role === "employee";
            const nextStatus = t.status === "open" ? "in_progress" : t.status === "in_progress" ? "completed" : "open";
            return (
              <article className="leave-entry" key={t.id}>
                <div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    <b>{t.title}</b>
                    <span className="org-badge">{t.owner_role}</span>
                    <span className="org-badge">{t.status.replace("_", " ")}</span>
                  </div>
                  {t.due_date && <small>Due: {t.due_date}</small>}
                </div>
                {canEdit && (
                  <button
                    disabled={busy}
                    onClick={() =>
                      void run(async () => {
                        await api(
                          `${basePath}/${plan.id}/tasks/${t.id}`,
                          { expected_revision: t.revision, status: nextStatus },
                          "PATCH",
                        );
                        await load();
                      })
                    }
                  >
                    {t.status === "completed" ? "Reopen" : `Mark ${nextStatus.replace("_", " ")}`}
                  </button>
                )}
              </article>
            );
          })}
          {data.staff && (
            <form
              className="leave-bar"
              style={{ marginTop: 8 }}
              onSubmit={(e) => {
                e.preventDefault();
                const text = (taskDraft[plan.id] || "").trim();
                if (text.length < 2) return;
                void run(async () => {
                  await api(`${basePath}/${plan.id}/tasks`, { title: text, owner_role: "hr" });
                  setTaskDraft((prev) => ({ ...prev, [plan.id]: "" }));
                  await load();
                });
              }}
            >
              <input
                placeholder="Add custom task…"
                value={taskDraft[plan.id] || ""}
                onChange={(e) => setTaskDraft((prev) => ({ ...prev, [plan.id]: e.target.value }))}
              />
              <button disabled={busy}>Add task</button>
            </form>
          )}
        </section>
      ))}
    </Panel>
  );
}
