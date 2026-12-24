import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type Person = { id: string; name: string; title: string | null };
type Meeting = {
  id: string;
  title: string;
  meeting_type: string;
  private: boolean;
  organizer_employee_id: string;
  organizer_name: string;
  starts_at: string;
  ends_at: string;
  location_or_link: string | null;
  agenda: string | null;
  external_provider: string | null;
  external_event_id: string | null;
  sync_status: string;
  sync_error: string | null;
  revision: number;
  cancelled: boolean;
  can_manage: boolean;
  participants: Person[];
  has_transcript: boolean;
  has_minutes: boolean;
  open_action_items: number;
  reminder_minutes: number[];
};
type Schedule = {
  staff: boolean;
  my_employee_id: string;
  meeting_types: string[];
  people: Person[];
  items: Meeting[];
};
type Availability = {
  available: boolean;
  busy: { id: string; name: string }[];
};
type AIPlan = {
  mode: "ai" | "local_parser";
  ai_configured: boolean;
  source_model: string | null;
  missing_config: string[];
  intent: string;
  title: string;
  meeting_type: string;
  starts_at: string | null;
  ends_at: string | null;
  participant_ids: string[];
  location_or_link: string | null;
  agenda: string | null;
  missing_fields: string[];
  explanation: string;
  availability: Availability | null;
};
type Reminder = {
  id: string;
  meeting_id: string;
  title: string;
  meeting_type: string;
  minutes_before: number;
  remind_at: string;
  meeting_starts_at: string;
  due: boolean;
  status: string;
};
type ActionItem = {
  id: string;
  meeting_id: string;
  meeting_title?: string;
  title: string;
  assignee_employee_id: string | null;
  assignee_name: string | null;
  due_date: string | null;
  status: "open" | "in_progress" | "completed";
  completed_at: string | null;
  revision: number;
};
type Collab = {
  meeting_id: string;
  can_manage: boolean;
  transcript: {
    consent_confirmed: boolean;
    consent_note: string;
    transcript_text: string;
    updated_at: string;
  } | null;
  minutes: {
    summary: string;
    decisions: string | null;
    generated_by: "ai" | "manual";
    source_model: string | null;
    updated_at: string;
  } | null;
  action_items: ActionItem[];
  reminders: { id: string; minutes_before: number; remind_at: string; status: string }[];
};
type Provider = {
  id: string;
  label: string;
  notes: string;
  scopes: string[];
  configured: boolean;
  missing_env: string[];
  status: string;
  account_email: string | null;
  last_error: string | null;
};

const TYPE_LABELS: Record<string, string> = {
  hr_meeting: "HR meeting",
  one_on_one: "1:1 meeting",
  induction: "Induction",
  team_meeting: "Team meeting",
  performance_review: "Performance review",
  exit_interview: "Exit interview",
};

const PROVIDER_LABELS: Record<string, string> = {
  google_calendar: "Google Calendar",
  google_meet: "Google Meet",
  outlook: "Microsoft Outlook",
  microsoft_teams: "Microsoft Teams",
  zoom: "Zoom",
};

const PRIVATE_TYPES = new Set(["one_on_one", "performance_review", "exit_interview"]);
const REMINDER_OPTIONS = [
  { minutes: 15, label: "15 min before" },
  { minutes: 60, label: "1 hour before" },
  { minutes: 1440, label: "1 day before" },
];

function localInput(value: string) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
}

function safeHref(value: string | null): string | null {
  if (!value) return null;
  try {
    const parsed = new URL(value);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") return parsed.href;
  } catch {
    return null;
  }
  return null;
}

type Tab = "schedule" | "reminders" | "actions" | "integrations";

export default function Meetings({ initial = "" }: { initial?: string }) {
  const { activeOrg, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/meetings";

  const [tab, setTab] = useState<Tab>("schedule");
  const [includePast, setIncludePast] = useState(false);
  const [data, setData] = useState<Schedule | null>(null);
  const [reminders, setReminders] = useState<Reminder[]>([]);
  const [allActions, setAllActions] = useState<ActionItem[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  // Form state
  const [edit, setEdit] = useState<Meeting | "new" | null>(null);
  const [formTitle, setFormTitle] = useState("");
  const [meetingType, setMeetingType] = useState("hr_meeting");
  const [formStart, setFormStart] = useState("");
  const [formEnd, setFormEnd] = useState("");
  const [formLocation, setFormLocation] = useState("");
  const [formAgenda, setFormAgenda] = useState("");
  const [formReminders, setFormReminders] = useState<number[]>([15]);
  const [formProvider, setFormProvider] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [availability, setAvailability] = useState<Availability | null>(null);

  // Veymant AI coordinator state
  const [aiPrompt, setAiPrompt] = useState(initial);
  const [aiPlan, setAiPlan] = useState<AIPlan | null>(null);

  // Per-meeting collaboration state
  const [activeMeeting, setActiveMeeting] = useState<Meeting | null>(null);
  const [collab, setCollab] = useState<Collab | null>(null);
  const [consentChecked, setConsentChecked] = useState(false);
  const [consentNote, setConsentNote] = useState("");
  const [transcriptText, setTranscriptText] = useState("");
  const [minutesSummary, setMinutesSummary] = useState("");
  const [minutesDecisions, setMinutesDecisions] = useState("");
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskAssignee, setNewTaskAssignee] = useState("");
  const [newTaskDue, setNewTaskDue] = useState("");

  useEffect(() => {
    if (initial) setAiPrompt(initial);
  }, [initial]);

  const loadSchedule = useCallback(async () => {
    if (!activeOrg?.id) return;
    const sched = (await api(basePath + (includePast ? "?include_past=true" : ""))) as Schedule;
    setData(sched);
    return sched;
  }, [activeOrg?.id, api, basePath, includePast]);

  const loadTabData = useCallback(
    async (target: Tab, isStaff?: boolean) => {
      if (!activeOrg?.id) return;
      if (target === "reminders") {
        const res = (await api(basePath + "/reminders")) as { items: Reminder[] };
        setReminders(res.items);
      } else if (target === "actions") {
        const res = (await api(basePath + "/action-items")) as { items: ActionItem[] };
        setAllActions(res.items);
      } else if (target === "integrations" && (isStaff ?? data?.staff)) {
        const res = (await api(basePath + "/providers")) as { providers: Provider[] };
        setProviders(res.providers);
      }
    },
    [activeOrg?.id, api, basePath, data?.staff],
  );

  useEffect(() => {
    if (!activeOrg?.id) {
      setData(null);
      return;
    }
    let live = true;
    setError("");
    api(basePath + (includePast ? "?include_past=true" : ""))
      .then((d) => {
        if (live) setData(d as Schedule);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [activeOrg?.id, api, basePath, includePast]);

  useEffect(() => {
    if (!data) return;
    void loadTabData(tab, data.staff).catch((e) => setError(errorText(e)));
  }, [tab, data?.staff, loadTabData]);

  async function runAction(fn: () => Promise<void>) {
    if (busy) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(errorText(e));
      const status = (e as { status?: number })?.status ?? 0;
      if ([403, 404, 409].includes(status)) {
        if (status !== 409) {
          setEdit(null);
          setActiveMeeting(null);
          setCollab(null);
        }
        try {
          await loadSchedule();
        } catch {
          setData(null);
        }
      }
    } finally {
      setBusy(false);
    }
  }

  function openNew() {
    setError("");
    setNotice("");
    setAvailability(null);
    setFormTitle("");
    setMeetingType("hr_meeting");
    setFormStart("");
    setFormEnd("");
    setFormLocation("");
    setFormAgenda("");
    setFormReminders([15]);
    setFormProvider("");
    setSelectedIds(data?.my_employee_id ? [data.my_employee_id] : []);
    setEdit("new");
    setActiveMeeting(null);
    setCollab(null);
  }

  function openEdit(row: Meeting) {
    setError("");
    setNotice("");
    setAvailability(null);
    setFormTitle(row.title);
    setMeetingType(row.meeting_type);
    setFormStart(localInput(row.starts_at));
    setFormEnd(localInput(row.ends_at));
    setFormLocation(row.location_or_link ?? "");
    setFormAgenda(row.agenda ?? "");
    setFormReminders(row.reminder_minutes.length ? row.reminder_minutes : [15]);
    setFormProvider(row.external_provider ?? "");
    setSelectedIds(row.participants.map((p) => p.id));
    setEdit(row);
    setActiveMeeting(null);
    setCollab(null);
  }

  function applyAIPlan(plan: AIPlan) {
    setFormTitle(plan.title || "");
    setMeetingType(plan.meeting_type || "hr_meeting");
    setFormStart(plan.starts_at ? localInput(plan.starts_at) : "");
    setFormEnd(plan.ends_at ? localInput(plan.ends_at) : "");
    setFormLocation(plan.location_or_link || "");
    setFormAgenda(plan.agenda || "");
    setFormReminders([15]);
    setFormProvider("");
    setSelectedIds(plan.participant_ids.length ? plan.participant_ids : data?.my_employee_id ? [data.my_employee_id] : []);
    setAvailability(plan.availability);
    setEdit("new");
    setNotice("Proposed meeting loaded into the form. Review all details and click Save meeting to confirm.");
  }

  async function openCollab(row: Meeting) {
    setError("");
    setNotice("");
    setEdit(null);
    setActiveMeeting(row);
    setCollab(null);
    await runAction(async () => {
      const c = (await api(basePath + "/" + row.id + "/collab")) as Collab;
      setCollab(c);
      setConsentChecked(!!c.transcript?.consent_confirmed);
      setConsentNote(c.transcript?.consent_note ?? "");
      setTranscriptText(c.transcript?.transcript_text ?? "");
      setMinutesSummary(c.minutes?.summary ?? "");
      setMinutesDecisions(c.minutes?.decisions ?? "");
    });
  }

  function parseWindow() {
    if (
      !formStart ||
      !formEnd ||
      !Number.isFinite(Date.parse(formStart)) ||
      !Number.isFinite(Date.parse(formEnd)) ||
      localInput(formStart) !== formStart ||
      localInput(formEnd) !== formEnd ||
      Date.parse(formEnd) <= Date.parse(formStart)
    ) {
      return null;
    }
    return {
      starts_at: new Date(formStart).toISOString(),
      ends_at: new Date(formEnd).toISOString(),
    };
  }

  function toggleParticipant(id: string) {
    setAvailability(null);
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function toggleReminder(mins: number) {
    setFormReminders((prev) => (prev.includes(mins) ? prev.filter((m) => m !== mins) : [...prev, mins]));
  }

  function saveMeeting(e: FormEvent) {
    e.preventDefault();
    const win = parseWindow();
    if (!win) {
      setError("Choose valid local start and end times with the end after the start.");
      return;
    }
    if (!selectedIds.length) {
      setError("Select at least one active participant.");
      return;
    }
    const current = edit && edit !== "new" ? edit : null;
    void runAction(async () => {
      const saved = (await api(basePath + (current ? "/" + current.id + "/reschedule" : ""), {
        title: formTitle.trim(),
        meeting_type: meetingType,
        starts_at: win.starts_at,
        ends_at: win.ends_at,
        participant_ids: selectedIds,
        location_or_link: formLocation.trim() || null,
        agenda: formAgenda.trim() || null,
        reminder_minutes: formReminders,
        sync_provider: formProvider || null,
        ...(current ? { expected_revision: current.revision } : {}),
      })) as Meeting;
      setEdit(null);
      setAvailability(null);
      setAiPlan(null);
      await loadSchedule();
      setNotice(
        saved.sync_status === "not_configured" || saved.sync_status === "failed"
          ? `Meeting saved in Veymant. External sync status: ${saved.sync_status} (${saved.sync_error ?? "check Integrations"}).`
          : current
            ? "Meeting rescheduled."
            : "Meeting scheduled.",
      );
    });
  }

  async function patchActionItem(item: ActionItem, status: ActionItem["status"]) {
    await runAction(async () => {
      await api(
        basePath + "/" + item.meeting_id + "/action-items/" + item.id,
        { status, expected_revision: item.revision },
        "PATCH",
      );
      if (activeMeeting && activeMeeting.id === item.meeting_id) {
        const c = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
        setCollab(c);
      }
      if (tab === "actions") await loadTabData("actions");
      await loadSchedule();
      setNotice("Action item updated.");
    });
  }

  if (!activeOrg) {
    return (
      <Panel title="Meetings">
        <p>Select or create an organization to manage HR meetings.</p>
      </Panel>
    );
  }

  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const current = edit && edit !== "new" ? edit : null;

  return (
    <Panel
      title="Meetings"
      action={
        <div className="leave-bar">
          {data?.staff && tab === "schedule" && !edit && (
            <button className="solid" disabled={busy} onClick={openNew}>
              Schedule meeting
            </button>
          )}
          <button
            disabled={busy}
            onClick={() =>
              void runAction(async () => {
                await loadSchedule();
                await loadTabData(tab);
              })
            }
          >
            Refresh
          </button>
        </div>
      }
    >
      <div className="leave-bar" role="tablist" aria-label="Meeting sections" style={{ marginBottom: 12 }}>
        <button
          role="tab"
          aria-selected={tab === "schedule"}
          className={tab === "schedule" ? "solid" : ""}
          onClick={() => setTab("schedule")}
        >
          Schedule
        </button>
        <button
          role="tab"
          aria-selected={tab === "reminders"}
          className={tab === "reminders" ? "solid" : ""}
          onClick={() => setTab("reminders")}
        >
          Reminders
        </button>
        <button
          role="tab"
          aria-selected={tab === "actions"}
          className={tab === "actions" ? "solid" : ""}
          onClick={() => setTab("actions")}
        >
          Action items
        </button>
        {data?.staff && (
          <button
            role="tab"
            aria-selected={tab === "integrations"}
            className={tab === "integrations" ? "solid" : ""}
            onClick={() => setTab("integrations")}
          >
            Integrations
          </button>
        )}
      </div>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}

      {tab === "schedule" && (
        <>
          {data?.staff && !edit && !activeMeeting && (
            <form
              className="rec-form"
              style={{ marginBottom: 16 }}
              onSubmit={(e) => {
                e.preventDefault();
                if (!aiPrompt.trim()) return;
                void runAction(async () => {
                  const res = (await api(basePath + "/ai/plan", {
                    instruction: aiPrompt.trim(),
                  })) as AIPlan;
                  setAiPlan(res);
                });
              }}
            >
              <label>
                Veymant AI meeting coordinator
                <input
                  value={aiPrompt}
                  onChange={(e) => setAiPrompt(e.target.value)}
                  maxLength={600}
                  placeholder='e.g., Schedule a 1:1 "Q1 Check-in" with Eli Employee tomorrow at 10:00 for 45 minutes'
                />
              </label>
              <div className="leave-bar">
                <button className="solid" disabled={busy || aiPrompt.trim().length < 4}>
                  Plan with Veymant AI
                </button>
                <label className="line" style={{ gap: 6, marginLeft: "auto" }}>
                  <input
                    type="checkbox"
                    checked={includePast}
                    onChange={(e) => setIncludePast(e.target.checked)}
                  />
                  <span>Show past meetings</span>
                </label>
              </div>
              {aiPlan && (
                <div className="org-plan-card" style={{ marginTop: 10 }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <strong>Proposed action: {aiPlan.intent}</strong>
                    <span className="org-badge">
                      {aiPlan.mode === "ai"
                        ? `AI · ${aiPlan.source_model}`
                        : "Local scheduling rules"}
                    </span>
                  </div>
                  <small>{aiPlan.explanation}</small>
                  {aiPlan.missing_config.length > 0 && (
                    <small>
                      To enable live LLM coordination, set: {aiPlan.missing_config.join(", ")}.
                    </small>
                  )}
                  <p style={{ margin: "6px 0" }}>
                    <b>{aiPlan.title}</b> ({TYPE_LABELS[aiPlan.meeting_type] ?? aiPlan.meeting_type})
                    {aiPlan.starts_at && aiPlan.ends_at && (
                      <>
                        {" "}
                        · {new Date(aiPlan.starts_at).toLocaleString()} –{" "}
                        {new Date(aiPlan.ends_at).toLocaleString()}
                      </>
                    )}
                  </p>
                  {aiPlan.availability && (
                    <p className={aiPlan.availability.available ? "" : "error"}>
                      {aiPlan.availability.available
                        ? "All matched participants are available."
                        : "Unavailable: " + aiPlan.availability.busy.map((b) => b.name).join(", ") + "."}
                    </p>
                  )}
                  {aiPlan.missing_fields.length > 0 && (
                    <small>Missing: {aiPlan.missing_fields.join(", ")}</small>
                  )}
                  <div className="leave-bar" style={{ marginTop: 8 }}>
                    <button type="button" className="solid" onClick={() => applyAIPlan(aiPlan)}>
                      Review in form
                    </button>
                    <button type="button" onClick={() => setAiPlan(null)}>
                      Dismiss
                    </button>
                  </div>
                </div>
              )}
            </form>
          )}

          {edit && data?.staff && (
            <form className="rec-form" onSubmit={saveMeeting} style={{ marginBottom: 16 }}>
              <div className="rec-form-grid">
                <label>
                  Title
                  <input
                    required
                    minLength={2}
                    maxLength={140}
                    value={formTitle}
                    onChange={(e) => setFormTitle(e.target.value)}
                    placeholder="e.g., Q1 performance check-in"
                  />
                </label>
                <label>
                  Meeting type
                  <select value={meetingType} onChange={(e) => setMeetingType(e.target.value)}>
                    {(data.meeting_types || Object.keys(TYPE_LABELS)).map((t) => (
                      <option key={t} value={t}>
                        {TYPE_LABELS[t] ?? t}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Start
                  <input
                    type="datetime-local"
                    required
                    value={formStart}
                    onChange={(e) => {
                      setFormStart(e.target.value);
                      setAvailability(null);
                    }}
                  />
                </label>
                <label>
                  End
                  <input
                    type="datetime-local"
                    required
                    value={formEnd}
                    onChange={(e) => {
                      setFormEnd(e.target.value);
                      setAvailability(null);
                    }}
                  />
                </label>
                <label>
                  Room or meeting link (optional)
                  <input
                    maxLength={500}
                    value={formLocation}
                    onChange={(e) => setFormLocation(e.target.value)}
                    placeholder="Conference Room B or https://..."
                  />
                </label>
                <label>
                  Sync to external provider (optional)
                  <select value={formProvider} onChange={(e) => setFormProvider(e.target.value)}>
                    <option value="">Veymant calendar only</option>
                    {Object.entries(PROVIDER_LABELS).map(([pid, label]) => (
                      <option key={pid} value={pid}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Agenda (optional)
                <textarea
                  rows={3}
                  maxLength={1500}
                  value={formAgenda}
                  onChange={(e) => setFormAgenda(e.target.value)}
                  placeholder="Topics or preparation notes for participants"
                />
              </label>
              <fieldset style={{ border: "1px solid var(--line)", borderRadius: 10, padding: 12 }}>
                <legend>Reminders</legend>
                <div className="leave-bar">
                  {REMINDER_OPTIONS.map((opt) => (
                    <label key={opt.minutes} className="line" style={{ gap: 6, cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={formReminders.includes(opt.minutes)}
                        onChange={() => toggleReminder(opt.minutes)}
                      />
                      <span>{opt.label}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <fieldset
                className="rec-form-grid"
                style={{ border: "1px solid var(--line)", borderRadius: 10, padding: 12 }}
              >
                <legend>Participants ({selectedIds.length})</legend>
                {data.people.map((person) => (
                  <label key={person.id} className="line" style={{ gap: 8, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(person.id)}
                      onChange={() => toggleParticipant(person.id)}
                    />
                    <span>{[person.name, person.title].filter(Boolean).join(" · ")}</span>
                  </label>
                ))}
              </fieldset>
              <small>
                Times use {tz}.{" "}
                {PRIVATE_TYPES.has(meetingType)
                  ? "Private meeting: visible only to you (organizer) and selected participants."
                  : "Shared HR meeting: visible to staff and selected participants."}{" "}
                Availability checks never disclose event titles or reasons.
              </small>
              {availability && (
                <p className={availability.available ? "" : "error"} role="status">
                  {availability.available
                    ? "All selected participants are available for this time."
                    : "Unavailable: " + availability.busy.map((b) => b.name).join(", ") + "."}
                </p>
              )}
              <div className="leave-bar">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    const win = parseWindow();
                    if (!win) {
                      setError("Choose valid local start and end times with the end after the start.");
                      return;
                    }
                    if (!selectedIds.length) {
                      setError("Select at least one participant to check availability.");
                      return;
                    }
                    void runAction(async () => {
                      const res = (await api(basePath + "/availability", {
                        participant_ids: selectedIds,
                        starts_at: win.starts_at,
                        ends_at: win.ends_at,
                        exclude_meeting_id: current?.id ?? null,
                      })) as Availability;
                      setAvailability(res);
                    });
                  }}
                >
                  Check availability
                </button>
                <button className="solid" disabled={busy}>
                  Save meeting
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setEdit(null);
                    setAvailability(null);
                  }}
                >
                  Back
                </button>
              </div>
            </form>
          )}

          {activeMeeting && collab && (
            <section className="org-plan-card" style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <div>
                  <strong>{activeMeeting.title} · Notes, Transcript & Action Items</strong>
                  <div>
                    <small>
                      {new Date(activeMeeting.starts_at).toLocaleString()} ({tz})
                    </small>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setActiveMeeting(null);
                    setCollab(null);
                  }}
                >
                  Close
                </button>
              </div>

              <hr style={{ margin: "12px 0", borderColor: "var(--line)" }} />
              <h4>Consent-based Transcript</h4>
              {collab.can_manage ? (
                <form
                  className="rec-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!consentChecked) {
                      setError("Confirm all participants consented before saving a transcript.");
                      return;
                    }
                    void runAction(async () => {
                      await api(
                        basePath + "/" + activeMeeting.id + "/transcript",
                        {
                          consent_confirmed: true,
                          consent_note: consentNote.trim(),
                          transcript_text: transcriptText.trim(),
                        },
                        "PUT",
                      );
                      const updated = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
                      setCollab(updated);
                      await loadSchedule();
                      setNotice("Consented transcript saved.");
                    });
                  }}
                >
                  <label className="line" style={{ gap: 8 }}>
                    <input
                      type="checkbox"
                      checked={consentChecked}
                      onChange={(e) => setConsentChecked(e.target.checked)}
                    />
                    <span>All meeting participants explicitly consented to transcription</span>
                  </label>
                  <label>
                    Consent record note
                    <input
                      required
                      minLength={4}
                      maxLength={300}
                      value={consentNote}
                      onChange={(e) => setConsentNote(e.target.value)}
                      placeholder="e.g., Verbal consent confirmed at start of call on 2026-12-21"
                    />
                  </label>
                  <label>
                    Transcript
                    <textarea
                      rows={4}
                      required
                      minLength={10}
                      value={transcriptText}
                      onChange={(e) => setTranscriptText(e.target.value)}
                      placeholder="Paste or enter meeting transcript text…"
                    />
                  </label>
                  <div className="leave-bar">
                    <button className="solid" disabled={busy}>
                      Save transcript
                    </button>
                    <button
                      type="button"
                      disabled={busy || !collab.transcript}
                      onClick={() =>
                        void runAction(async () => {
                          await api(basePath + "/" + activeMeeting.id + "/minutes/generate", {});
                          const updated = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
                          setCollab(updated);
                          setMinutesSummary(updated.minutes?.summary ?? "");
                          setMinutesDecisions(updated.minutes?.decisions ?? "");
                          await loadSchedule();
                          setNotice("AI minutes generated and action items extracted.");
                        })
                      }
                    >
                      Generate AI minutes & action items
                    </button>
                  </div>
                </form>
              ) : collab.transcript ? (
                <div>
                  <small>Consent: {collab.transcript.consent_note}</small>
                  <p style={{ whiteSpace: "pre-wrap" }}>{collab.transcript.transcript_text}</p>
                </div>
              ) : (
                <p>No consented transcript recorded yet.</p>
              )}

              <hr style={{ margin: "12px 0", borderColor: "var(--line)" }} />
              <h4>Minutes & Summary (MoM)</h4>
              {collab.minutes && (
                <small>
                  Source: {collab.minutes.generated_by === "ai" ? `AI (${collab.minutes.source_model})` : "Manual"}
                </small>
              )}
              {collab.can_manage ? (
                <form
                  className="rec-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void runAction(async () => {
                      await api(
                        basePath + "/" + activeMeeting.id + "/minutes",
                        {
                          summary: minutesSummary.trim(),
                          decisions: minutesDecisions.trim() || null,
                        },
                        "PUT",
                      );
                      const updated = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
                      setCollab(updated);
                      await loadSchedule();
                      setNotice("Minutes saved.");
                    });
                  }}
                >
                  <label>
                    Summary
                    <textarea
                      rows={3}
                      required
                      minLength={5}
                      value={minutesSummary}
                      onChange={(e) => setMinutesSummary(e.target.value)}
                      placeholder="Key discussion points"
                    />
                  </label>
                  <label>
                    Decisions (optional)
                    <textarea
                      rows={2}
                      value={minutesDecisions}
                      onChange={(e) => setMinutesDecisions(e.target.value)}
                      placeholder="Agreed decisions"
                    />
                  </label>
                  <button className="solid" disabled={busy}>
                    Save manual minutes
                  </button>
                </form>
              ) : collab.minutes ? (
                <>
                  <p style={{ whiteSpace: "pre-wrap" }}>{collab.minutes.summary}</p>
                  {collab.minutes.decisions && (
                    <p style={{ whiteSpace: "pre-wrap" }}>
                      <b>Decisions:</b> {collab.minutes.decisions}
                    </p>
                  )}
                </>
              ) : (
                <p>No minutes recorded yet.</p>
              )}

              <hr style={{ margin: "12px 0", borderColor: "var(--line)" }} />
              <h4>Action items & follow-ups ({collab.action_items.length})</h4>
              {collab.action_items.map((item) => (
                <article className="leave-entry" key={item.id}>
                  <div>
                    <b>{item.title}</b>
                    <small>
                      {item.assignee_name ? `Assignee: ${item.assignee_name}` : "Unassigned"}
                      {item.due_date ? ` · Due ${item.due_date}` : ""}
                    </small>
                  </div>
                  <div className="leave-bar">
                    <select
                      aria-label={`Status for ${item.title}`}
                      value={item.status}
                      disabled={busy}
                      onChange={(e) => void patchActionItem(item, e.target.value as ActionItem["status"])}
                    >
                      <option value="open">Open</option>
                      <option value="in_progress">In progress</option>
                      <option value="completed">Completed</option>
                    </select>
                    {collab.can_manage && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void runAction(async () => {
                            await api(
                              basePath + "/" + activeMeeting.id + "/action-items/" + item.id,
                              undefined,
                              "DELETE",
                            );
                            const updated = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
                            setCollab(updated);
                            await loadSchedule();
                            setNotice("Action item deleted.");
                          })
                        }
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </article>
              ))}
              {collab.can_manage && (
                <form
                  className="rec-form"
                  style={{ marginTop: 10 }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    void runAction(async () => {
                      await api(basePath + "/" + activeMeeting.id + "/action-items", {
                        title: newTaskTitle.trim(),
                        assignee_employee_id: newTaskAssignee || null,
                        due_date: newTaskDue || null,
                      });
                      setNewTaskTitle("");
                      setNewTaskAssignee("");
                      setNewTaskDue("");
                      const updated = (await api(basePath + "/" + activeMeeting.id + "/collab")) as Collab;
                      setCollab(updated);
                      await loadSchedule();
                      setNotice("Action item added.");
                    });
                  }}
                >
                  <div className="rec-form-grid">
                    <label>
                      Task title
                      <input
                        required
                        minLength={2}
                        maxLength={240}
                        value={newTaskTitle}
                        onChange={(e) => setNewTaskTitle(e.target.value)}
                        placeholder="Follow up on onboarding checklist"
                      />
                    </label>
                    <label>
                      Assignee (optional)
                      <select value={newTaskAssignee} onChange={(e) => setNewTaskAssignee(e.target.value)}>
                        <option value="">Unassigned</option>
                        {data?.people.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Due date (optional)
                      <input type="date" value={newTaskDue} onChange={(e) => setNewTaskDue(e.target.value)} />
                    </label>
                  </div>
                  <button className="solid" disabled={busy}>
                    Add action item
                  </button>
                </form>
              )}
            </section>
          )}

          {data && !data.items.length && <p>No meetings found.</p>}
          {data?.items.map((row) => {
            const href = safeHref(row.location_or_link);
            return (
              <article className="leave-entry" key={row.id}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <b>{row.title}</b>
                    <span className="org-badge">{TYPE_LABELS[row.meeting_type] ?? row.meeting_type}</span>
                    {row.private && <span className="org-badge">Private</span>}
                    {row.cancelled && <span className="org-badge">Cancelled</span>}
                    {row.sync_status !== "local_only" && (
                      <span className="org-badge">
                        {row.external_provider ? PROVIDER_LABELS[row.external_provider] ?? row.external_provider : "Sync"}: {row.sync_status}
                      </span>
                    )}
                    {row.has_minutes && <span className="org-badge">Minutes</span>}
                    {row.open_action_items > 0 && (
                      <span className="org-badge">{row.open_action_items} open task(s)</span>
                    )}
                  </div>
                  <small>
                    {new Date(row.starts_at).toLocaleString()} –{" "}
                    {new Date(row.ends_at).toLocaleString()} ({tz})
                  </small>
                  <small>
                    Organizer: {row.organizer_name} · Participants:{" "}
                    {row.participants.map((p) => p.name).join(", ") || "None"}
                  </small>
                  {row.location_or_link && (
                    <small>
                      Location:{" "}
                      {href ? (
                        <a href={href} target="_blank" rel="noopener noreferrer">
                          {row.location_or_link}
                        </a>
                      ) : (
                        row.location_or_link
                      )}
                    </small>
                  )}
                  {row.sync_error && <small className="error">Sync note: {row.sync_error}</small>}
                  {row.agenda && <p style={{ margin: "6px 0 0", whiteSpace: "pre-wrap" }}>{row.agenda}</p>}
                </div>
                <div className="leave-bar">
                  <button disabled={busy} onClick={() => void openCollab(row)}>
                    Minutes & tasks
                  </button>
                  {row.can_manage && !row.cancelled && Date.parse(row.starts_at) > Date.now() && !edit && (
                    <>
                      <button disabled={busy} onClick={() => openEdit(row)}>
                        Reschedule
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => {
                          if (confirm('Cancel meeting "' + row.title + '"?')) {
                            void runAction(async () => {
                              await api(basePath + "/" + row.id + "/cancel", {
                                expected_revision: row.revision,
                              });
                              await loadSchedule();
                              setNotice("Meeting cancelled.");
                            });
                          }
                        }}
                      >
                        Cancel meeting
                      </button>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </>
      )}

      {tab === "reminders" && (
        <>
          {!reminders.length && <p>No scheduled or due meeting reminders.</p>}
          {reminders.map((rem) => (
            <article className="leave-entry" key={rem.id}>
              <div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <b>{rem.title}</b>
                  <span className="org-badge">{TYPE_LABELS[rem.meeting_type] ?? rem.meeting_type}</span>
                  {rem.due && <span className="org-badge">Due now</span>}
                </div>
                <small>
                  Reminder at {new Date(rem.remind_at).toLocaleString()} ({rem.minutes_before} min before{" "}
                  {new Date(rem.meeting_starts_at).toLocaleString()})
                </small>
              </div>
              <button
                disabled={busy}
                onClick={() =>
                  void runAction(async () => {
                    await api(basePath + "/reminders/" + rem.id + "/dismiss", {});
                    await loadTabData("reminders");
                    setNotice("Reminder dismissed.");
                  })
                }
              >
                Dismiss
              </button>
            </article>
          ))}
        </>
      )}

      {tab === "actions" && (
        <>
          {!allActions.length && <p>No meeting action items found.</p>}
          {allActions.map((item) => (
            <article className="leave-entry" key={item.id}>
              <div>
                <b>{item.title}</b>
                <small>
                  {item.meeting_title ? `${item.meeting_title} · ` : ""}
                  {item.assignee_name ? `Assignee: ${item.assignee_name}` : "Unassigned"}
                  {item.due_date ? ` · Due ${item.due_date}` : ""}
                </small>
              </div>
              <select
                aria-label={`Status for ${item.title}`}
                value={item.status}
                disabled={busy}
                onChange={(e) => void patchActionItem(item, e.target.value as ActionItem["status"])}
              >
                <option value="open">Open</option>
                <option value="in_progress">In progress</option>
                <option value="completed">Completed</option>
              </select>
            </article>
          ))}
        </>
      )}

      {tab === "integrations" && data?.staff && (
        <>
          <small>
            Official OAuth integrations for calendar & video providers. Veymant never fabricates meeting links or
            calendar availability.
          </small>
          {providers.map((prov) => (
            <article className="leave-entry" key={prov.id} style={{ marginTop: 10 }}>
              <div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <b>{prov.label}</b>
                  <span className="org-badge">
                    {!prov.configured
                      ? "Not configured"
                      : prov.status === "connected"
                        ? "Connected"
                        : "Ready to connect"}
                  </span>
                </div>
                <small>{prov.notes}</small>
                {prov.account_email && <small>Account: {prov.account_email}</small>}
                {!prov.configured && (
                  <small className="error">Missing server env: {prov.missing_env.join(", ")}</small>
                )}
                {prov.last_error && <small className="error">Last error: {prov.last_error}</small>}
              </div>
              <div className="leave-bar">
                {prov.status === "connected" ? (
                  <button
                    disabled={busy}
                    onClick={() =>
                      void runAction(async () => {
                        await api(basePath + "/providers/" + prov.id + "/disconnect", {});
                        await loadTabData("integrations", true);
                        setNotice(`${prov.label} disconnected.`);
                      })
                    }
                  >
                    Disconnect
                  </button>
                ) : (
                  <button
                    className="solid"
                    disabled={busy || !prov.configured}
                    title={!prov.configured ? `Missing: ${prov.missing_env.join(", ")}` : undefined}
                    onClick={() =>
                      void runAction(async () => {
                        const res = (await api(basePath + "/providers/" + prov.id + "/connect", {})) as {
                          authorize_url: string;
                        };
                        window.location.assign(res.authorize_url);
                      })
                    }
                  >
                    Connect
                  </button>
                )}
              </div>
            </article>
          ))}
        </>
      )}
    </Panel>
  );
}
