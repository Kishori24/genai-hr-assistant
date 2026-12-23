import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Dept = {
  id: string;
  name: string;
  code: string | null;
  description: string | null;
  parent_id: string | null;
  parent_name: string | null;
  manager_employee_id: string | null;
  manager_name: string | null;
  headcount: number;
};
type Payload = {
  staff: boolean;
  people: { id: string; name: string }[];
  items: Dept[];
};

export default function Departments() {
  const { activeOrg, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/departments";
  const [data, setData] = useState<Payload | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [parentId, setParentId] = useState("");
  const [managerId, setManagerId] = useState("");
  const [description, setDescription] = useState("");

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
        name: name.trim(),
        code: code.trim() || null,
        description: description.trim() || null,
        parent_id: parentId || null,
        manager_employee_id: managerId || null,
      });
      setName(""); setCode(""); setDescription(""); setParentId(""); setManagerId("");
      await load();
      setNotice("Department created.");
    });
  }

  if (!activeOrg) {
    return (
      <Panel title="Departments Hierarchy">
        <p>Select or create an organization to manage departments.</p>
      </Panel>
    );
  }

  return (
    <Panel title="Departments Hierarchy" action={<button disabled={busy} onClick={() => void run(load)}>Refresh</button>}>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {data?.staff && (
        <form className="rec-form" onSubmit={create} style={{ marginBottom: 16 }}>
          <div className="rec-form-grid">
            <label>
              Department name
              <input required minLength={2} maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g., Engineering" />
            </label>
            <label>
              Code (optional)
              <input maxLength={24} value={code} onChange={(e) => setCode(e.target.value)} placeholder="ENG" />
            </label>
            <label>
              Parent department
              <select value={parentId} onChange={(e) => setParentId(e.target.value)}>
                <option value="">Top-level department</option>
                {data.items.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
            <label>
              Department head
              <select value={managerId} onChange={(e) => setManagerId(e.target.value)}>
                <option value="">Unassigned</option>
                {data.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
          </div>
          <label>
            Description (optional)
            <input maxLength={400} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <button className="solid" disabled={busy}>Create department</button>
        </form>
      )}

      {data && !data.items.length && <p>No departments defined yet.</p>}
      {data?.items.map((d) => (
        <article className="leave-entry" key={d.id}>
          <div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
              <b>{d.name}</b>
              {d.code && <span className="org-badge">{d.code}</span>}
              <span className="org-badge">{d.headcount} employee{d.headcount === 1 ? "" : "s"}</span>
            </div>
            <small>
              {d.parent_name ? `Parent: ${d.parent_name}` : "Top-level"}
              {d.manager_name ? ` · Head: ${d.manager_name}` : ""}
              {d.description ? ` · ${d.description}` : ""}
            </small>
          </div>
          {data.staff && (
            <button disabled={busy} onClick={() => void run(async () => { await api(`${basePath}/${d.id}`, undefined, "DELETE"); await load(); })}>
              Delete
            </button>
          )}
        </article>
      ))}
    </Panel>
  );
}
