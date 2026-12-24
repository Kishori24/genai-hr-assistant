import { Shifts } from "./Shifts";
import { FormEvent, useEffect, useState } from "react";
import { Clock3, RefreshCw } from "lucide-react";
import { Panel, errorText, useSpace } from "./shared";

type Entry = {
  id: string;
  name?: string;
  start: string;
  end: string | null;
  recorded_start: string;
  recorded_end: string | null;
  status: "open" | "draft" | "pending" | "approved" | "returned";
  revision: number;
  seconds: number | null;
  correction: string | null;
  review_note: string | null;
};
type Report = {
  open: Entry | null;
  history: Entry[];
  more: boolean;
  queue: Entry[];
  can_review: boolean;
  approved_month_seconds: number;
  approved_week_seconds?: number;
  regular_week_seconds?: number;
  overtime_week_seconds?: number;
};

function duration(seconds: number) {
  return (
    Math.floor(seconds / 3600) +
    "h " +
    Math.floor((seconds % 3600) / 60) +
    "m " +
    (seconds % 60) +
    "s"
  );
}
function stamp(iso: string) {
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
}
function local(iso: string) {
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 19);
}
function Running({ entry }: { entry: Entry }) {
  const [now, tick] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <div>
      <strong>
        {duration(
          Math.max(0, Math.floor((now - Date.parse(entry.start)) / 1000)),
        )}
      </strong>
      <small>Clocked in at {stamp(entry.start)}</small>
    </div>
  );
}

export default function Attendance() {
  const { activeOrg, api, go, orgsLoading } = useSpace();
  const [report, setReport] = useState<Report | null>(null);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [edit, setEdit] = useState("");
  const base = "/organizations/" + activeOrg?.id + "/attendance";
  const load = (skip: number) =>
    api(base + "?offset=" + skip) as Promise<Report>;
  useEffect(() => {
    if (!activeOrg) return;
    let live = true;
    load(0)
      .then((r) => {
        if (live) setReport(r);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      })
      .finally(() => {
        if (live) setBusy(false);
      });
    return () => {
      live = false;
    };
  }, [base]);
  if (!activeOrg)
    return orgsLoading ? (
      <div className="skeleton">Loading…</div>
    ) : (
      <Panel title="Attendance">
        <p>Join or create an organization to track your time.</p>
        <button onClick={() => go("Organization")}>Open Organization</button>
      </Panel>
    );

  async function act(
    path = "",
    body: object = {},
    success = "",
    skip = offset,
  ) {
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (path) {
        await api(base + path, body);
        setMessage(success);
      }
      setReport(await load(skip));
      setOffset(skip);
      setEdit("");
    } catch (e) {
      setError(errorText(e));
      const status = (e as { status?: number }).status;
      if (status === 403 || status === 404 || status === 409) {
        setReport(null);
        setEdit("");
      }
    } finally {
      setBusy(false);
    }
  }
  function submitCorrection(e: FormEvent<HTMLFormElement>, r: Entry) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const start = String(data.get("start")),
      end = String(data.get("end"));
    if (
      !Number.isFinite(Date.parse(start)) ||
      !Number.isFinite(Date.parse(end))
    ) {
      setError("Choose both times.");
      return;
    }
    const correction = {
      start: new Date(start).toISOString(),
      end: new Date(end).toISOString(),
      reason: data.get("reason"),
    };
    void act(
      "/" + r.id + "/submit",
      { expected_revision: r.revision, correction },
      "Correction sent for review.",
    );
  }
  function item(r: Entry, staff = false) {
    const revision = { expected_revision: r.revision };
    const path = "/" + r.id;
    return (
      <article className="time-entry" key={r.id}>
        <div className="leave-entry">
          <div>
            {staff && <strong>{r.name}</strong>}
            <div>
              {stamp(r.start)} – {stamp(r.end!)}
            </div>
            <small>
              {duration(r.seconds!)} · {r.status}
            </small>
          </div>
          {!staff && (r.status === "draft" || r.status === "returned") && (
            <div className="leave-bar">
              <button
                disabled={busy}
                onClick={() => setEdit(edit === r.id ? "" : r.id)}
              >
                Correct times
              </button>
              <button
                className="solid"
                disabled={busy}
                onClick={() =>
                  void act(
                    path + "/submit",
                    revision,
                    "Recorded times sent for review.",
                  )
                }
              >
                Submit recorded times
              </button>
            </div>
          )}
        </div>
        {r.correction && (
          <p>
            Correction requested · {r.correction}
            <small>
              Recorded · {stamp(r.recorded_start)} – {stamp(r.recorded_end!)}
            </small>
          </p>
        )}
        {r.review_note && <p>Reviewer · {r.review_note}</p>}
        {edit === r.id && !staff && (
          <form className="rec-form" onSubmit={(e) => submitCorrection(e, r)}>
            <div className="rec-form-grid">
              <label>
                Corrected start
                <input
                  type="datetime-local"
                  step="1"
                  required
                  name="start"
                  defaultValue={local(r.start)}
                />
              </label>
              <label>
                Corrected end
                <input
                  type="datetime-local"
                  step="1"
                  required
                  name="end"
                  defaultValue={local(r.end!)}
                />
              </label>
              <label className="rec-span-full">
                Reason
                <input
                  required
                  maxLength={500}
                  name="reason"
                  defaultValue={r.correction ?? ""}
                />
              </label>
            </div>
            <button className="solid" disabled={busy}>
              Request correction
            </button>
          </form>
        )}
        {staff && (
          <form
            className="rec-form"
            onSubmit={(e) => {
              e.preventDefault();
              const note = String(
                new FormData(e.currentTarget).get("note") || "",
              ).trim();
              const decision = (
                (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement
              )?.value;
              if (!decision) return;
              if (decision === "return" && !note) {
                setError("Provide a note to return this entry.");
                return;
              }
              void act(
                path + "/review",
                { ...revision, note, decision },
                "Review saved.",
              );
            }}
          >
            <label>
              Review note
              <input
                name="note"
                placeholder="Required when returning an entry"
                maxLength={500}
              />
            </label>
            <div className="leave-bar">
              <button disabled={busy} value="return">
                Return for changes
              </button>
              <button disabled={busy} className="solid" value="approve">
                Approve time
              </button>
            </div>
          </form>
        )}
      </article>
    );
  }
  const current = report?.open;
  return (
    <div className="leave-page">
      <div className="row">
        <div>
          <h1>Attendance</h1>
          <small>
            {activeOrg.name} ·{" "}
            {Intl.DateTimeFormat().resolvedOptions().timeZone}
          </small>
        </div>
        <button
          aria-label="Refresh attendance"
          disabled={busy}
          onClick={() => void act()}
        >
          <RefreshCw />
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {message && (
        <p className="org-success" role="status">
          {message}
        </p>
      )}
      {busy && !report && <div className="skeleton">Loading time entries…</div>}
      {report && (
        <>
          <div className="box time-clock">
            <div className="leave-bar">
              <Clock3 />
              {current ? (
                <Running entry={current} />
              ) : (
                <strong>Clocked out</strong>
              )}
            </div>
            <button
              className="solid"
              disabled={busy}
              onClick={() =>
                current
                  ? void act(
                      "/" + current.id + "/clock-out",
                      { expected_revision: current.revision },
                      "Time recorded. Review the draft below.",
                      0,
                    )
                  : void act("/clock-in", {}, "Clocked in.", 0)
              }
            >
              {current ? "Clock out" : "Clock in"}
            </button>
            <div>
              <small>Approved this month · UTC</small>
              <strong>{duration(report.approved_month_seconds)}</strong>
              {typeof report.approved_week_seconds === "number" && (
                <small style={{ display: "block", marginTop: 4 }}>
                  This week: {duration(report.regular_week_seconds ?? 0)} regular ·{" "}
                  {duration(report.overtime_week_seconds ?? 0)} overtime (40h UTC threshold)
                </small>
              )}
            </div>
          </div>
          <small>
            Veymant records clock events on the server. No location, keyboard or
            camera monitoring.
          </small>
          <Shifts />
          {report.can_review && (
            <Panel title={"Entries to review · " + report.queue.length}>
              {report.queue.length ? (
                report.queue.map((r) => item(r, true))
              ) : (
                <p>No timesheets awaiting your review.</p>
              )}
            </Panel>
          )}
          <Panel title="My timesheet">
            {report.history.length ? (
              report.history.map((r) => item(r))
            ) : (
              <p>
                Clock out to create a draft entry. Review your times before
                submitting.
              </p>
            )}
            {(offset > 0 || report.more) && (
              <div className="leave-bar">
                <button
                  disabled={busy || !offset}
                  onClick={() => void act("", {}, "", offset - 20)}
                >
                  Previous
                </button>
                <button
                  disabled={busy || !report.more}
                  onClick={() => void act("", {}, "", offset + 20)}
                >
                  Next
                </button>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
