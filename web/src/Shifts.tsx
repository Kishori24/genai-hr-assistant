import { FormEvent, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Shift = {
  id: string;
  employee_id: string;
  name: string;
  starts_at: string;
  ends_at: string;
  revision: number;
  cancelled: boolean;
};
type Schedule = {
  staff: boolean;
  people: { id: string; name: string; title: string | null }[];
  items: Shift[];
};
function local(value: string) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}
export function Shifts() {
  const { activeOrg, api } = useSpace();
  const path = "/organizations/" + activeOrg?.id + "/shifts";
  const [data, setData] = useState<Schedule | null>(null);
  const [error, setError] = useState("");
  const [edit, setEdit] = useState<Shift | "new" | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    api(path)
      .then((d) => {
        if (live) setData(d);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [path]);
  async function update(route = "", body?: object) {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (body) await api(path + route, body);
      setEdit(null);
      setData(await api(path));
    } catch (e) {
      setError(errorText(e));
      if ([403, 404, 409].includes((e as { status: number }).status)) {
        setEdit(null);
        setData(null);
      }
    } finally {
      setBusy(false);
    }
  }
  const current = edit === "new" ? null : edit;
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const start = String(form.get("start")),
      end = String(form.get("end"));
    if (
      !Number.isFinite(Date.parse(start)) ||
      !Number.isFinite(Date.parse(end)) ||
      local(start) !== start ||
      local(end) !== end ||
      Date.parse(end) <= Date.parse(start)
    ) {
      setError("Choose valid local times with the end after the start.");
      return;
    }
    void update(current ? "/" + current.id + "/reschedule" : "", {
      employee_id: current?.employee_id ?? form.get("employee"),
      starts_at: new Date(start).toISOString(),
      ends_at: new Date(end).toISOString(),
      expected_revision: current?.revision,
    });
  }
  return (
    <Panel
      title="Upcoming shifts"
      action={
        <button disabled={busy} onClick={() => void update()}>
          Refresh shifts
        </button>
      }
    >
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {data?.staff && !edit && (
        <button
          className="solid"
          disabled={busy}
          onClick={() => setEdit("new")}
        >
          Schedule shift
        </button>
      )}
      {edit && data?.staff && (
        <form className="rec-form" key={current?.id ?? "new"} onSubmit={save}>
          <div className="rec-form-grid">
            <label>
              Employee
              <select
                name="employee"
                disabled={!!current}
                required
                defaultValue={current?.employee_id ?? ""}
              >
                <option value="" disabled>
                  Select employee
                </option>
                {data.people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {[p.name, p.title].filter(Boolean).join(" · ")}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Shift start
              <input
                type="datetime-local"
                required
                name="start"
                defaultValue={current ? local(current.starts_at) : ""}
              />
            </label>
            <label>
              Shift end
              <input
                type="datetime-local"
                required
                name="end"
                defaultValue={current ? local(current.ends_at) : ""}
              />
            </label>
          </div>
          <small>
            Enter times in {Intl.DateTimeFormat().resolvedOptions().timeZone}.
            Leave dates are checked in UTC.
          </small>
          <div className="leave-bar">
            <button className="solid" disabled={busy}>
              Save shift
            </button>
            <button type="button" disabled={busy} onClick={() => setEdit(null)}>
              Back
            </button>
          </div>
        </form>
      )}
      {data && !data.items.length && <p>No upcoming shifts.</p>}
      {data?.items.map((row) => (
        <article className="leave-entry" key={row.id}>
          <div>
            <b>{row.name}</b>
            <small>
              {new Date(row.starts_at).toLocaleString()} –{" "}
              {new Date(row.ends_at).toLocaleString()}
            </small>
          </div>
          {row.cancelled ? (
            <span className="org-badge">Cancelled</span>
          ) : (
            data.staff &&
            Date.parse(row.starts_at) > Date.now() &&
            !edit && (
              <div className="leave-bar">
                <button disabled={busy} onClick={() => setEdit(row)}>
                  Reschedule
                </button>
                <button
                  disabled={busy}
                  onClick={() => {
                    if (confirm("Cancel this shift for " + row.name + "?"))
                      void update("/" + row.id + "/cancel", {
                        expected_revision: row.revision,
                      });
                  }}
                >
                  Cancel shift
                </button>
              </div>
            )
          )}
        </article>
      ))}
      <RecurringRosters path={path} staff={!!data?.staff} people={data?.people ?? []} onGenerated={() => void update()} />
    </Panel>
  );
}

type ShiftTemplate = {
  id: string;
  employee_id: string;
  employee_name: string;
  title: string;
  weekdays: number[];
  start_minute: number;
  duration_minutes: number;
  timezone_name: string;
};

const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function fmtMinute(m: number) {
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

function RecurringRosters({
  path,
  staff,
  people,
  onGenerated,
}: {
  path: string;
  staff: boolean;
  people: { id: string; name: string; title: string | null }[];
  onGenerated: () => void;
}) {
  const { api } = useSpace();
  const [templates, setTemplates] = useState<ShiftTemplate[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [empId, setEmpId] = useState("");
  const [title, setTitle] = useState("Weekday Shift");
  const [startTime, setStartTime] = useState("09:00");
  const [duration, setDuration] = useState(480);
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

  const todayPlus1 = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const todayPlus14 = new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 10);
  const [genStart, setGenStart] = useState(todayPlus1);
  const [genEnd, setGenEnd] = useState(todayPlus14);

  async function refresh() {
    try {
      const res = (await api(path + "/templates")) as { items: ShiftTemplate[] };
      setTemplates(res.items);
    } catch (e) {
      setErr(errorText(e));
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!empId || !days.length) return;
    setBusy(true); setErr(""); setMsg("");
    try {
      const [hh, mm] = startTime.split(":").map(Number);
      await api(path + "/templates", {
        employee_id: empId,
        title: title.trim(),
        weekdays: days,
        start_minute: (hh || 0) * 60 + (mm || 0),
        duration_minutes: Number(duration),
        timezone_name: tz,
      });
      setMsg("Recurring shift template created.");
      await refresh();
    } catch (error) {
      setErr(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  async function generate(tpl: ShiftTemplate) {
    setBusy(true); setErr(""); setMsg("");
    try {
      const res = (await api(path + "/templates/" + tpl.id + "/generate", {
        start_date: genStart,
        end_date: genEnd,
      })) as { created: number; skipped: number };
      setMsg(`Generated ${res.created} shift(s) for ${tpl.employee_name} (${res.skipped} skipped for conflicts/leave).`);
      onGenerated();
    } catch (error) {
      setErr(errorText(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section style={{ marginTop: 20, paddingTop: 14, borderTop: "1px solid var(--line)" }}>
      <h3>Recurring shift rosters</h3>
      {err && <p className="error" role="alert">{err}</p>}
      {msg && <p role="status">{msg}</p>}

      {staff && (
        <form className="rec-form" onSubmit={create} style={{ marginBottom: 12 }}>
          <div className="rec-form-grid">
            <label>
              Employee
              <select required value={empId} onChange={(e) => setEmpId(e.target.value)}>
                <option value="">Select employee</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            </label>
            <label>
              Roster title
              <input required minLength={2} maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label>
              Start time ({tz})
              <input type="time" required value={startTime} onChange={(e) => setStartTime(e.target.value)} />
            </label>
            <label>
              Duration (minutes)
              <input type="number" min={15} max={720} required value={duration} onChange={(e) => setDuration(Number(e.target.value))} />
            </label>
          </div>
          <div className="leave-bar" role="group" aria-label="Weekdays">
            {DAY_LABELS.map((label, idx) => (
              <button
                type="button"
                key={label}
                className={days.includes(idx) ? "solid" : ""}
                onClick={() => setDays((cur) => cur.includes(idx) ? cur.filter((d) => d !== idx) : [...cur, idx].sort())}
              >
                {label}
              </button>
            ))}
          </div>
          <button className="solid" disabled={busy || !empId || !days.length}>Create recurring template</button>
        </form>
      )}

      {staff && templates.length > 0 && (
        <div className="rec-form-grid" style={{ marginBottom: 10 }}>
          <label>
            Generate from
            <input type="date" value={genStart} onChange={(e) => setGenStart(e.target.value)} />
          </label>
          <label>
            Generate until (max 62 days)
            <input type="date" value={genEnd} onChange={(e) => setGenEnd(e.target.value)} />
          </label>
        </div>
      )}

      {!templates.length && <p>No recurring shift templates yet.</p>}
      {templates.map((tpl) => (
        <article className="leave-entry" key={tpl.id}>
          <div>
            <b>{tpl.title} · {tpl.employee_name}</b>
            <small>
              {tpl.weekdays.map((d) => DAY_LABELS[d]).join(", ")} at {fmtMinute(tpl.start_minute)} ({tpl.timezone_name}) · {tpl.duration_minutes}m
            </small>
          </div>
          {staff && (
            <div className="leave-bar">
              <button className="solid" disabled={busy} onClick={() => void generate(tpl)}>Generate shifts</button>
              <button
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api(path + "/templates/" + tpl.id, undefined, "DELETE");
                    await refresh();
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Delete
              </button>
            </div>
          )}
        </article>
      ))}
    </section>
  );
}
