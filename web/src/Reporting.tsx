import { useState } from "react";
import { Network } from "lucide-react";
import { errorText, useSpace } from "./shared";
type Person = {
  id: string;
  name: string;
  title: string | null;
  department: string | null;
  manager_id: string | null;
};
type Chart = { people: Person[]; editable: boolean };

export function Reporting() {
  const { api, activeOrg } = useSpace();
  const [chart, setChart] = useState<Chart | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [collapsed, collapse] = useState<Set<string>>(new Set());
  const base = "/organizations/" + activeOrg?.id + "/reporting";
  const people = chart?.people ?? [];
  const person = people.find((p) => p.id === selected);
  const children = new Map<string | null, Person[]>();
  for (const p of people) {
    const group = children.get(p.manager_id) ?? [];
    group.push(p);
    children.set(p.manager_id, group);
  }
  async function load(change?: { person: Person; manager: string | null }) {
    setBusy(true);
    setError("");
    try {
      if (change)
        await api(base + "/" + change.person.id, {
          expected_manager_id: change.person.manager_id,
          manager_id: change.manager,
        });
      setChart(await api(base));
      setSelected("");
      collapse(new Set());
    } catch (e) {
      setError(errorText(e));
      setChart(null);
    } finally {
      setBusy(false);
    }
  }
  function branch(id: string | null): React.ReactNode {
    return (
      <ul>
        {children.get(id)?.map((p) => {
          const total = children.get(p.id)?.length ?? 0;
          const expanded = !collapsed.has(p.id);
          return (
            <li key={p.id}>
              <div className="leave-bar">
                {total > 0 && (
                  <button
                    type="button"
                    aria-expanded={expanded}
                    aria-label={"Direct reports of " + p.name}
                    onClick={() => {
                      const next = new Set(collapsed);
                      if (expanded) next.add(p.id);
                      else next.delete(p.id);
                      collapse(next);
                    }}
                  >
                    {expanded ? "−" : "+"} {total}
                  </button>
                )}
                <div>
                  <b>{p.name}</b>
                  <small>
                    {[p.title, p.department].filter(Boolean).join(" · ")}
                  </small>
                </div>
                {chart?.editable && (
                  <button
                    disabled={busy}
                    type="button"
                    onClick={() => setSelected(p.id)}
                    aria-label={"Change manager for " + p.name}
                  >
                    Change manager
                  </button>
                )}
              </div>
              {total > 0 && expanded && branch(p.id)}
            </li>
          );
        })}
      </ul>
    );
  }
  return (
    <section className="box org-tree">
      <div className="row">
        <button
          type="button"
          aria-expanded={open}
          disabled={busy}
          onClick={() => {
            setOpen(!open);
            if (!open) void load();
          }}
        >
          <Network />
          Organization chart
        </button>
        {open && (
          <button disabled={busy} onClick={() => void load()}>
            Reload chart
          </button>
        )}
      </div>
      {open && (
        <>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {busy && <p role="status">Updating chart…</p>}
          {chart && (
            <>
              <small>
                Employees without a manager are shown at the top level.
                Reporting lines do not grant staff permissions.
              </small>
              {chart.editable && person && (
                <form
                  key={person.id}
                  className="rec-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void load({
                      person,
                      manager:
                        String(new FormData(e.currentTarget).get("manager")) ||
                        null,
                    });
                  }}
                >
                  <label>
                    Manager for {person.name}
                    <select
                      aria-label={"Manager for " + person.name}
                      name="manager"
                      defaultValue={person.manager_id ?? ""}
                    >
                      <option value="">No manager</option>
                      {people
                        .filter((p) => p.id !== person.id)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {[p.name, p.title, p.department]
                              .filter(Boolean)
                              .join(" · ")}
                          </option>
                        ))}
                    </select>
                  </label>
                  <div className="leave-bar">
                    <button className="solid" disabled={busy}>
                      Save reporting line
                    </button>
                    <button type="button" onClick={() => setSelected("")}>
                      Cancel
                    </button>
                  </div>
                </form>
              )}
              <div className="tree-scroll">{branch(null)}</div>
            </>
          )}
        </>
      )}
    </section>
  );
}
