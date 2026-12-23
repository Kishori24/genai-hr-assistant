import { useCallback, useEffect, useRef, useState } from "react";
import { errorText, Panel, useSpace } from "./shared";

const categories = {
  performance: [
    "Performance goal",
    "Describe the outcome, success measure and evidence required.",
  ],
  learning: [
    "Learning",
    "Include the course name and what counts as completion.",
  ],
  compliance: [
    "Compliance",
    "Identify the policy version and acknowledgement required.",
  ],
  engagement: [
    "Employee feedback",
    "Ask a specific question. Responses are visible to HR.",
  ],
  offboarding: [
    "Offboarding",
    "Describe a handover or equipment return. This does not disable an account.",
  ],
};
type Kind = keyof typeof categories;
const decisions = {
  submit: "Submit response",
  return: "Request changes",
  complete: "Verify completion",
  cancel: "Cancel assignment",
};
type Action = keyof typeof decisions;
type Item = {
  id: string;
  kind: Kind;
  title: string;
  employee: string;
  instructions: string;
  due: string;
  status: string;
  revision: number;
  actions: Action[];
  history: { action: string; note: string; at: string }[];
};
type Queue = {
  staff: boolean;
  today: string;
  people: { id: string; name: string; email: string }[];
  items: Item[];
};

export default function Assignments() {
  const { activeOrg, api } = useSpace();
  const [queue, setQueue] = useState<Queue | null>(null);
  const [kind, setKind] = useState<Kind>("performance");
  const [filter, setFilter] = useState("open");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const serial = useRef(0);
  const path = `/organizations/${activeOrg?.id}/assignments`;
  const load = useCallback(async () => {
    if (!activeOrg) return;
    const request = ++serial.current;
    try {
      const result = await api(path);
      if (request === serial.current) {
        setQueue(result);
        setError("");
      }
    } catch (e) {
      if (request === serial.current) {
        setQueue(null);
        setError(errorText(e));
      }
    }
  }, [path, api, activeOrg?.id]);
  useEffect(() => {
    void load();
    return () => {
      serial.current++;
    };
  }, [load]);
  async function write(
    url: string,
    body: Record<string, unknown>,
    form: HTMLFormElement,
  ) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api(url, body, "POST");
      form.reset();
      setMessage("Assignment " + result.status + ".");
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  if (!activeOrg)
    return (
      <Panel title="Assignments">
        Choose an organization to view your work.
      </Panel>
    );
  const items = queue?.items || [];
  const open = items.filter(
    (i) => !["completed", "cancelled"].includes(i.status),
  );
  const views: Record<string, Item[]> = {
    open,
    overdue: open.filter(
      (i) => i.due < (queue?.today || "") && i.status !== "submitted",
    ),
    submitted: open.filter((i) => i.status === "submitted"),
    closed: items.filter((i) => !open.includes(i)),
  };
  return (
    <>
      <div className="row">
        <div>
          <h1>Assignments</h1>
          <p>{activeOrg.name} · Due dates in UTC</p>
        </div>
        <button disabled={busy} onClick={() => void load()}>
          Refresh assignments
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {queue?.staff && (
        <Panel title="Assign work">
          <details>
            <summary>New assignment</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void write(
                  path,
                  {
                    ...Object.fromEntries(new FormData(e.currentTarget)),
                    kind,
                  },
                  e.currentTarget,
                );
              }}
            >
              <div className="org-inline-form" style={{ flexWrap: "wrap" }}>
                <label>
                  Work type
                  <select
                    value={kind}
                    onChange={(e) => setKind(e.target.value as Kind)}
                  >
                    {Object.entries(categories).map(([k, [label]]) => (
                      <option key={k} value={k}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Assigned employee
                  <select name="employee_id" required>
                    <option value="">Choose employee</option>
                    {queue.people.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} · {p.email}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Due date
                  <input required type="date" name="due" min={queue.today} />
                </label>
              </div>
              <label>
                Assignment title
                <input required name="title" minLength={2} maxLength={160} />
              </label>
              <label>
                Instructions
                <textarea
                  required
                  name="instructions"
                  placeholder={categories[kind][1]}
                  minLength={5}
                  maxLength={2000}
                />
              </label>
              <button className="solid" disabled={busy || !queue.people.length}>
                Assign to employee
              </button>
              {!queue.people.length && (
                <p>Invite another employee to assign work.</p>
              )}
            </form>
          </details>
        </Panel>
      )}
      {queue && (
        <>
          <div className="chips">
            {Object.entries(views).map(([name, list]) => (
              <button
                key={name}
                aria-pressed={filter === name}
                className={filter === name ? "solid" : ""}
                onClick={() => setFilter(name)}
              >
                {name[0].toUpperCase() + name.slice(1)} ({list.length})
              </button>
            ))}
          </div>
          {!views[filter].length && <p>No assignments in this view.</p>}
          {views[filter].map((i) => (
            <Panel key={i.id + "-" + i.revision} title={i.title}>
              <small>
                {categories[i.kind][0]} · {i.employee} · Due {i.due} ·{" "}
                {i.status}
              </small>
              <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {i.instructions}
              </p>
              <ol>
                {i.history.map((entry, n) => (
                  <li key={n} style={{ overflowWrap: "anywhere" }}>
                    <strong>{entry.action}</strong> ·{" "}
                    {new Date(entry.at).toLocaleString()}{" "}
                    {entry.note && <p>{entry.note}</p>}
                  </li>
                ))}
              </ol>
              {!!i.actions.length && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const action = (
                      e.nativeEvent as SubmitEvent
                    ).submitter?.getAttribute("value");
                    if (!action || !i.actions.includes(action as Action))
                      return;
                    if (
                      ["complete", "cancel"].includes(action) &&
                      !window.confirm(
                        `${decisions[action as Action]} for ${i.employee}?`,
                      )
                    )
                      return;
                    void write(
                      path + "/" + i.id,
                      {
                        revision: i.revision,
                        action,
                        note: new FormData(e.currentTarget).get("note"),
                      },
                      e.currentTarget,
                    );
                  }}
                >
                  <label>
                    {i.actions.includes("submit")
                      ? "Response or evidence"
                      : "Review note"}
                    <textarea
                      required
                      minLength={2}
                      maxLength={2000}
                      name="note"
                    />
                  </label>
                  <small>Visible to the employee and HR staff.</small>
                  <div className="chips">
                    {i.actions.map((action) => (
                      <button key={action} disabled={busy} value={action}>
                        {decisions[action]}
                      </button>
                    ))}
                  </div>
                </form>
              )}
            </Panel>
          ))}
        </>
      )}
    </>
  );
}
