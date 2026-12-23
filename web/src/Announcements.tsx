import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Announcement = {
  id: string;
  title: string;
  body: string;
  priority: "normal" | "important" | "urgent";
  audience: "all" | "staff" | "employees";
  department: string | null;
  pinned: boolean;
  author_name: string;
  read: boolean;
  read_count: number | null;
  created_at: string;
};
type Payload = {
  staff: boolean;
  unread_count: number;
  items: Announcement[];
};

export default function Announcements() {
  const { activeOrg, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/announcements";
  const [data, setData] = useState<Payload | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [priority, setPriority] = useState<"normal" | "important" | "urgent">("normal");
  const [audience, setAudience] = useState<"all" | "staff" | "employees">("all");
  const [department, setDepartment] = useState("");
  const [pinned, setPinned] = useState(false);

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

  function publish(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await api(basePath, {
        title: title.trim(),
        body: body.trim(),
        priority,
        audience,
        department: department.trim() || null,
        pinned,
      });
      setTitle(""); setBody(""); setDepartment(""); setPinned(false);
      await load();
      setNotice("Announcement published.");
    });
  }

  if (!activeOrg) {
    return (
      <Panel title="Announcements">
        <p>Select or create an organization to view internal announcements.</p>
      </Panel>
    );
  }

  return (
    <Panel
      title={`Announcements${data?.unread_count ? ` (${data.unread_count} unread)` : ""}`}
      action={<button disabled={busy} onClick={() => void run(load)}>Refresh</button>}
    >
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {data?.staff && (
        <form className="rec-form" onSubmit={publish} style={{ marginBottom: 16 }}>
          <div className="rec-form-grid">
            <label>
              Title
              <input required minLength={3} maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g., Q1 All-Hands" />
            </label>
            <label>
              Priority
              <select value={priority} onChange={(e) => setPriority(e.target.value as "normal" | "important" | "urgent")}>
                <option value="normal">Normal</option>
                <option value="important">Important</option>
                <option value="urgent">Urgent</option>
              </select>
            </label>
            <label>
              Audience
              <select value={audience} onChange={(e) => setAudience(e.target.value as "all" | "staff" | "employees")}>
                <option value="all">All members</option>
                <option value="employees">Employees</option>
                <option value="staff">HR & Admin staff only</option>
              </select>
            </label>
            <label>
              Department filter (optional)
              <input maxLength={100} value={department} onChange={(e) => setDepartment(e.target.value)} placeholder="e.g., Engineering" />
            </label>
          </div>
          <label>
            Message
            <textarea required rows={3} minLength={5} maxLength={6000} value={body} onChange={(e) => setBody(e.target.value)} />
          </label>
          <label className="line" style={{ gap: 8 }}>
            <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />
            <span>Pin to top of workspace feed</span>
          </label>
          <button className="solid" disabled={busy}>Publish announcement</button>
        </form>
      )}

      {data && !data.items.length && <p>No announcements yet.</p>}
      {data?.items.map((a) => (
        <article className="org-plan-card" key={a.id} style={{ marginBottom: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
            <div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <b>{a.title}</b>
                {a.pinned && <span className="org-badge">Pinned</span>}
                <span className="org-badge">{a.priority.toUpperCase()}</span>
                <span className="org-badge">{a.audience}</span>
                {a.department && <span className="org-badge">{a.department}</span>}
                {!a.read && <span className="org-badge">Unread</span>}
              </div>
              <small>
                {a.author_name} · {new Date(a.created_at).toLocaleString()}
                {data.staff && a.read_count !== null ? ` · ${a.read_count} acknowledged` : ""}
              </small>
            </div>
            <div className="leave-bar">
              {!a.read && (
                <button className="solid" disabled={busy} onClick={() => void run(async () => { await api(`${basePath}/${a.id}/read`, {}); await load(); })}>
                  Mark read
                </button>
              )}
              {data.staff && (
                <>
                  <button disabled={busy} onClick={() => void run(async () => { await api(`${basePath}/${a.id}`, { pinned: !a.pinned }, "PATCH"); await load(); })}>
                    {a.pinned ? "Unpin" : "Pin"}
                  </button>
                  <button disabled={busy} onClick={() => void run(async () => { await api(`${basePath}/${a.id}`, undefined, "DELETE"); await load(); })}>
                    Delete
                  </button>
                </>
              )}
            </div>
          </div>
          <p style={{ whiteSpace: "pre-wrap", marginTop: 8 }}>{a.body}</p>
        </article>
      ))}
    </Panel>
  );
}
