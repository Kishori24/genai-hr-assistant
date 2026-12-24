import { FormEvent, useEffect, useRef, useState } from "react";
import { CalendarDays, ChevronDown, ChevronUp } from "lucide-react";
import { CandidateInterview, StaffApplication, errorText, useSpace } from "./shared";

const rubric = [
  ["role_skills", "Role-specific skills", "Which required skill did they demonstrate?"],
  ["problem_solving", "Problem solving", "How did they approach a job-related problem?"],
  ["communication", "Workplace communication", "How did they explain a task or handoff?"],
] as const;
type Criterion = (typeof rubric)[number][0];
type Scorecard = Record<Criterion, number> & Record<`${Criterion}_evidence`, string>;
type StaffInterview = CandidateInterview & {
  id: string;
  revision: number;
  interviewer_user_id: string | null;
  interviewer_name: string | null;
  scorecard: Scorecard | null;
};
type InterviewPanel = {
  application_revision: number;
  interviewers: { user_id: string; full_name: string; role: string }[];
  items: StaffInterview[];
};
const statusLabels = { scheduled: "Scheduled", completed: "Completed", cancelled: "Cancelled" };
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const localTime = new Intl.DateTimeFormat(undefined, {
  weekday: "short", day: "numeric", month: "short", year: "numeric",
  hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

function localInput(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

const ROUND_OPTIONS = [
  "Screening",
  "Technical round 1",
  "Technical round 2",
  "Hiring manager",
  "Panel / System design",
  "Final HR round",
] as const;

function parseMeetingRound(details: string): { round: string; notes: string } {
  const m = details.match(/^\[([^\]]{2,40})\]\s*(.*)$/s);
  return m && (ROUND_OPTIONS as readonly string[]).includes(m[1]) ? { round: m[1].trim(), notes: m[2].trim() } : { round: "", notes: details };
}

export function InterviewSchedule({ interview }: { interview: CandidateInterview }) {
  const { status, starts_at, duration_minutes, meeting_details } = interview;
  const { round, notes } = parseMeetingRound(meeting_details);
  return (
    <div className={`job-interview-time ${status}`}>
      <CalendarDays aria-hidden />
      <div>
        <div className="job-interview-actions">
          <strong>{round || "Interview"}</strong>
          <span className={`org-badge ${status === "cancelled" ? "muted" : "ok"}`}>{statusLabels[status]}</span>
        </div>
        <time dateTime={starts_at}>{localTime.format(new Date(starts_at))}</time> · {duration_minutes} min
        {status === "scheduled" && <div className="rec-desc">{notes}</div>}
      </div>
    </div>
  );
}

function BookingFields({ panel, current }: { panel: InterviewPanel; current?: StaffInterview }) {
  const assigned = panel.interviewers.find((i) => i.user_id === current?.interviewer_user_id);
  const parsed = current ? parseMeetingRound(current.meeting_details) : { round: "Technical round 1", notes: "" };
  const initialRound = (ROUND_OPTIONS as readonly string[]).includes(parsed.round) ? parsed.round : "Technical round 1";
  return (
    <div className="rec-form-grid">
      <label>
        Interview round
        <select name="round" required defaultValue={initialRound}>
          {ROUND_OPTIONS.map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>
      </label>
      <label>
        Start time ({zone})
        <input type="datetime-local" name="start" required min={localInput(new Date())}
          defaultValue={current ? localInput(new Date(current.starts_at)) : ""} />
      </label>
      <label>
        Duration in minutes
        <input type="number" name="duration" min={15} max={180} required defaultValue={current?.duration_minutes ?? 45} />
      </label>
      <label>
        Interviewer
        <select name="interviewer" required defaultValue={assigned?.user_id ?? ""}>
          <option value="" disabled>Select staff member</option>
          {panel.interviewers.map((person) => (
            <option key={person.user_id} value={person.user_id}>{person.full_name} · {person.role}</option>
          ))}
        </select>
      </label>
      <label className="rec-span-full">
        Meeting details
        <textarea name="meeting" rows={2} maxLength={475} required defaultValue={parsed.notes}
          placeholder="Room and address, or an existing meeting link" />
      </label>
      <small className="rec-span-full">
        Internal schedule record only. Share the meeting link and calendar invitation directly with the candidate and interviewer.
      </small>
    </div>
  );
}

function ScorecardFields() {
  return (
    <>
      <strong>Interview scorecard</strong>
      <small>
        Rate only evidence relevant to this role. Staff can read your feedback.
        Submission is final and leaves the application stage unchanged.
      </small>
      {rubric.map(([key, label, hint]) => (
        <div className="rec-form-grid" key={key}>
          <label>
            {label}
            <select name={key} required defaultValue="">
              <option disabled value="">Select rating</option>
              <option value="1">1 · Well below requirements</option>
              <option value="2">2 · Partly meets</option>
              <option value="3">3 · Meets requirements</option>
              <option value="4">4 · Exceeds requirements</option>
              <option value="5">5 · Far exceeds</option>
            </select>
          </label>
          <label className="rec-span-2">
            {label} evidence
            <textarea name={`${key}_evidence`} rows={2} maxLength={1500} placeholder={hint} required />
          </label>
        </div>
      ))}
    </>
  );
}

function InterviewHistory({ item }: { item: StaffInterview }) {
  const card = item.scorecard;
  return (
    <div className="job-interview-history">
      <InterviewSchedule interview={item} />
      <small>Interviewer · {item.interviewer_name ?? "Deleted account"}</small>
      {card && (
        <details>
          <summary>View scorecard</summary>
          {rubric.map(([key, label]) => (
            <p key={key} className="rec-desc">
              <strong>{label} · {card[key]}/5</strong>{"\n"}{card[`${key}_evidence`]}
            </p>
          ))}
        </details>
      )}
    </div>
  );
}

type Action = "book" | "cancel" | "complete";

export function StaffInterviews({ application, onAccessLost, onRefresh }: {
  application: StaffApplication;
  onAccessLost: () => void;
  onRefresh: () => Promise<void>;
}) {
  const { api, user } = useSpace();
  const path = `/organizations/${application.organization_id}/applications/${application.id}/interviews`;
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState<InterviewPanel | null>(null);
  const [editing, setEditing] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [started, setStarted] = useState(false);
  const seq = useRef(0);
  const current = panel?.items.find((item) => item.status === "scheduled");

  useEffect(() => {
    const start = current ? Date.parse(current.starts_at) : Infinity;
    setStarted(start <= Date.now());
    if (!current || start <= Date.now()) return;
    const timer = window.setInterval(() => {
      if (Date.now() >= start) {
        setStarted(true);
        window.clearInterval(timer);
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [current]);

  // A queue refresh also invalidates any form bound to the previous revision.
  useEffect(() => {
    const request = ++seq.current;
    setPanel(null);
    setEditing(null);
    setBusy(false);
    if (!open) return;
    api(path).then((data: InterviewPanel) => {
      if (request === seq.current) setPanel(data);
    }).catch((e) => {
      if (request !== seq.current) return;
      if (e.status === 403 || e.status === 404) onAccessLost();
      else setError(errorText(e));
    });
    return () => { seq.current++; };
  }, [open, application, api, path, onAccessLost]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!panel || busy || !editing) return;
    const form = new FormData(event.currentTarget);
    const body: Record<string, unknown> = {
      expected_revision: current?.revision ?? panel.application_revision,
    };
    setError("");
    setNotice("");
    if (editing === "book") {
      const input = String(form.get("start"));
      const date = new Date(input);
      if (!Number.isFinite(date.getTime()) || localInput(date) !== input || date.getTime() <= Date.now()) {
        setError("Choose a valid future time in your local time zone.");
        return;
      }
      const round = String(form.get("round") || "").trim();
      const meeting = String(form.get("meeting") || "").trim();
      body.starts_at = date.toISOString();
      body.duration_minutes = Number(form.get("duration"));
      body.interviewer_user_id = form.get("interviewer");
      if (!meeting) throw new Error("Enter meeting details.");
      body.meeting_details = round ? `[${round}] ${meeting}` : meeting;
    } else if (editing === "complete") {
      const scorecard: Record<string, unknown> = {};
      for (const [key] of rubric) {
        scorecard[key] = Number(form.get(key));
        scorecard[`${key}_evidence`] = form.get(`${key}_evidence`);
      }
      body.scorecard = scorecard;
    }
    const action = editing === "book" ? "reschedule" : editing;
    const request = ++seq.current;
    setBusy(true);
    try {
      await api(current ? `${path}/${current.id}/${action}` : path, body);
      if (request !== seq.current) return;
      setNotice(editing === "complete" ? "Scorecard saved. Interview completed."
        : editing === "cancel" ? "Interview cancelled."
        : current ? "Interview rescheduled." : "Interview scheduled.");
      setEditing(null);
      setPanel(null);
      await onRefresh();
    } catch (e) {
      if (request !== seq.current) return;
      const status = (e as { status?: number }).status;
      if (status === 403 || status === 404) {
        onAccessLost();
        return;
      }
      setError(errorText(e));
      if (status === 409) {
        setEditing(null);
        setPanel(null);
        await onRefresh();
      }
    } finally {
      if (request === seq.current) setBusy(false);
    }
  }

  function edit(action: Action | null) {
    setEditing(action);
    setError("");
    setNotice("");
  }

  return (
    <section className="job-interviews" aria-label="Hiring interviews">
      {!open && application.scheduled_interview && <InterviewSchedule interview={application.scheduled_interview} />}
      <div className="job-interview-actions">
        <button type="button" className="chips-btn" aria-expanded={open} disabled={busy}
          onClick={() => { edit(null); setOpen(!open); }}>
          {open ? <ChevronUp /> : <ChevronDown />} {open ? "Hide interviews" : "Manage interviews"}
        </button>
        {application.assigned_to_me && !open && <span className="org-badge">Assigned to you</span>}
      </div>
      {notice && <span className="org-success" role="status">{notice}</span>}
      {error && <span className="error" role="alert">{error}</span>}
      {open && !panel && !error && <small>Loading interviews…</small>}
      {open && panel && (
        <>
          {current && (
            <>
              <InterviewSchedule interview={current} />
              <small>
                Interviewer · {current.interviewer_name}
                {current.interviewer_user_id === user.id && " (you)"}
                {!panel.interviewers.some((i) => i.user_id === current.interviewer_user_id)
                  && " · Staff access changed. Reschedule with an eligible interviewer."}
              </small>
            </>
          )}
          {!editing ? (
            <div className="job-interview-actions">
              <button type="button" className="solid" onClick={() => edit("book")}>
                {current ? "Reschedule" : "Schedule interview"}
              </button>
              {current && <button type="button" className="chips-btn" onClick={() => edit("cancel")}>Cancel interview</button>}
              {current?.interviewer_user_id === user.id && (
                started
                  ? <button type="button" className="solid" onClick={() => edit("complete")}>Fill scorecard</button>
                  : <small>Your scorecard opens at the interview start time.</small>
              )}
            </div>
          ) : (
            <form className="rec-form" onSubmit={submit}>
              {editing === "book" && <BookingFields panel={panel} current={current} />}
              {editing === "complete" && <ScorecardFields />}
              {editing === "cancel" && <strong>Cancel this interview? The applicant will see the cancellation.</strong>}
              <div className="job-interview-actions">
                <button className="solid" disabled={busy}>
                  {busy ? "Saving…" : editing === "complete" ? "Submit scorecard and complete"
                    : editing === "cancel" ? "Confirm cancellation"
                    : current ? "Save changes" : "Confirm schedule"}
                </button>
                <button type="button" disabled={busy} onClick={() => edit(null)}>Back</button>
              </div>
            </form>
          )}
          {panel.items.filter((item) => item.status !== "scheduled").map((item) => (
            <InterviewHistory key={item.id} item={item} />
          ))}
        </>
      )}
    </section>
  );
}
