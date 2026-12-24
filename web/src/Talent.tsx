import { useEffect, useState, FormEvent } from "react";
import {
  ArrowUpRight,
  RefreshCw,
  Plus,
  Search,
  BriefcaseBusiness,
  Users,
  CalendarDays,
  Clock3,
  ClipboardCheck,
  MessageSquareText,
  Scale,
  FileCheck2,
  UserPlus,
  Timer,
} from "lucide-react";
import { useSpace, isStaffRole, errorText } from "./shared";
import { ProfessionalProfile } from "./Organization";
type Round = {
  start: string;
  status: string;
  ratings: number[];
  evidence: string[];
  score: number | null;
};
type Application = {
  id: string;
  job: string;
  name: string;
  email: string;
  updated: string;
  years: number;
  education: string;
  skills: string[];
  status: string;
  offer: string;
  rounds: Round[];
  version: string;
  minimum: number | null;
  alignment: {
    matched: string[];
    unverified: string[];
    coverage: number | null;
  } | null;
};
type Pipeline = {
  as_of: string;
  metrics: Record<string, number | null>;
  stages: Record<string, number>;
  departments: Record<string, number>;
  applications: Application[];
  jobs: { id: string; title: string; revision: number; skills: string[] }[];
};
type Identity = Record<string, string>;
const readable = (s: string) => s.replaceAll("_", " ");
const date = (s: string) => new Date(s + "Z").toLocaleDateString();
function Bars({
  title,
  data,
  choose,
}: {
  title: string;
  data: Record<string, number>;
  choose?: (x: string) => void;
}) {
  const rows = Object.entries(data);
  const total = rows.reduce((sum, [, n]) => sum + n, 0);
  let offset = 0;
  const arcs = rows.map(([, n], i) => {
    const start = offset;
    offset += total ? (100 * n) / total : 0;
    return stageColor(i) + " " + start + "% " + offset + "%";
  });
  const peak = Math.max(1, ...Object.values(data));
  return (
    <section
      className={"box distribution" + (choose && total ? " withRing" : "")}
    >
      <div className="row">
        <h2>{title}</h2>
        {(!choose || !total) && <strong>{total}</strong>}
      </div>
      {!total && (
        <p className="quiet">
          {choose
            ? "Application stages will appear here when candidates are added."
            : "No open positions by department."}
        </p>
      )}
      {!!total && choose && (
        <div
          className="stageWheel"
          style={{ background: "conic-gradient(" + arcs.join(",") + ")" }}
        >
          <div>
            <strong>{total}</strong>
            <small>Applications</small>
          </div>
        </div>
      )}
      <div className="series">
        {!!total &&
          rows.map(([s, n], i) => {
            const label = (
              <>
                <span>
                  {choose && <i style={{ background: stageColor(i) }} />}
                  {readable(s)}
                </span>
                {choose ? (
                  <small>{Math.round((100 * n) / total)}%</small>
                ) : (
                  <progress aria-label={s} value={n} max={peak} />
                )}
                <b>{n}</b>
              </>
            );
            return choose ? (
              <button
                key={s}
                className="hbar"
                title={readable(s) + " / " + n + " of " + total}
                onClick={() => choose(s)}
              >
                {label}
              </button>
            ) : (
              <div key={s} className="hbar">
                {label}
              </div>
            );
          })}
      </div>
    </section>
  );
}
function stageColor(i: number) {
  return ["var(--accent)", "var(--copper)", "var(--iris)", "var(--sub)"][i % 4];
}
export default function Talent({
  view,
  recent,
}: {
  view: string;
  recent?: { page: string; text: string; at: string }[];
}) {
  const { activeOrg, api, go, ask, user } = useSpace();
  const [data, load] = useState<Pipeline>(),
    [identity, identify] = useState<Identity>(),
    [err, fail] = useState(""),
    [query, search] = useState(""),
    [selected, select] = useState(""),
    [tick, refresh] = useState(0),
    [adding, add] = useState(false),
    [busy, setBusy] = useState(false),
    [notice, notify] = useState("");
  const org = activeOrg!,
    staff = isStaffRole(org.role),
    personal = view === "Profile" || !staff,
    path = "/organizations/" + org.id + "/talent";
  useEffect(() => {
    let live = true,
      loading = false;
    async function read() {
      if (loading) return;
      loading = true;
      try {
        const result = await api(path + (personal ? "/identity" : "/pipeline"));
        if (live) {
          fail("");
          if (personal) identify(result);
          else load(result);
        }
      } catch (e) {
        if (live) {
          fail(errorText(e));
          load(undefined);
          identify(undefined);
        }
      } finally {
        loading = false;
      }
    }
    void read();
    const interval = setInterval(() => {
      if (!document.hidden) void read();
    }, 60000);
    return () => {
      live = false;
      clearInterval(interval);
    };
  }, [path, tick, personal]);
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget),
      job = data?.jobs.find((j) => j.id === form.get("job"));
    if (!job || busy) return;
    const base = {
      job_id: job.id,
      revision: job.revision,
      consent: form.has("consent"),
    };
    setBusy(true);
    notify("");
    try {
      const file = form.get("csv") as File;
      if (file?.size > 150000) throw Error("CSV exceeds 150 KB.");
      const result = file?.size
        ? await api(path + "/csv", { ...base, text: await file.text() })
        : await api(path + "/applications", {
            entries: [
              {
                ...base,
                name: form.get("name"),
                email: form.get("email"),
                skills: String(form.get("skills"))
                  .split(",")
                  .map((x) => x.trim())
                  .filter(Boolean),
                years: form.get("years") ? Number(form.get("years")) : null,
                education: form.get("education"),
                location: form.get("location"),
              },
            ],
          });
      add(false);
      refresh((x) => x + 1);
      select(result.ids[0]);
      search("");
      notify(result.ids.length + " application(s) recorded.");
    } catch (e) {
      notify(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const header = (
    <div className="row">
      <div>
        <small>
          {org.name} / {staff ? "Talent acquisition" : "My workspace"}
        </small>
        <h1>
          {view === "Dashboard"
            ? "HR Dashboard"
            : view === "Profile"
              ? "My HR Profile"
              : view === "Resume Analyzer"
                ? "Resume Analysis"
                : view === "Assessments"
                  ? "Candidate Assessments"
                  : view}
        </h1>
      </div>
      <button onClick={() => refresh((x) => x + 1)} aria-label="Refresh">
        <RefreshCw />
      </button>
    </div>
  );
  if (err)
    return (
      <>
        {header}
        <p role="alert">{err}</p>
      </>
    );
  if (personal && identity)
    return (
      <div className="talent">
        {header}
        <section className="box person profileBand">
          {identity.photo ? (
            <img
              src={identity.photo}
              width={72}
              height={72}
              style={{ borderRadius: "50%" }}
              alt="Profile"
            />
          ) : (
            <b className="monogram">{identity.name[0]}</b>
          )}
          <div>
            <h2>{identity.name}</h2>
            {identity.email}
            <p>
              {identity.title || "Team member"} · {org.name} · {identity.role}
            </p>
          </div>
        </section>
        <section className="box">
          <h2>Organization record</h2>
          <div className="fieldgrid">
            {Object.entries({
              Contact: identity.phone,
              "Employee ID": identity.code,
              Department: identity.department,
              "Reporting manager": identity.manager,
              "Office location": identity.location,
              Joined: identity.joined && date(identity.joined),
              Access: staff
                ? "Recruitment and employee services"
                : "Employee services",
            }).map(([k, v]) => (
              <div key={k}>
                <small>{k}</small>
                <div>{v || "Unassigned"}</div>
              </div>
            ))}
          </div>
          <button onClick={() => go("Settings")}>
            Security & notifications <ArrowUpRight />
          </button>
        </section>
        <details className="box">
          <summary>Contact & profile photo</summary>
          <form
            key={identity.contact_revision}
            onSubmit={async (e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget),
                file = f.get("photo") as File;
              setBusy(true);
              notify("");
              try {
                let photo = f.has("remove") ? "" : identity.photo;
                if (file?.size) {
                  if (
                    !["image/jpeg", "image/png", "image/webp"].includes(
                      file.type,
                    ) ||
                    file.size > 4000000
                  )
                    throw Error("Choose a JPG, PNG or WebP under 4 MB.");
                  const img = await createImageBitmap(file);
                  const canvas = document.createElement("canvas");
                  canvas.width = canvas.height = 192;
                  const edge = Math.min(img.height, img.width);
                  canvas
                    .getContext("2d")!
                    .drawImage(
                      img,
                      (img.width - edge) / 2,
                      (img.height - edge) / 2,
                      edge,
                      edge,
                      0,
                      0,
                      192,
                      192,
                    );
                  img.close();
                  photo = canvas.toDataURL("image/jpeg", 0.8);
                }
                identify(
                  await api(
                    path + "/identity",
                    {
                      contact_revision: identity.contact_revision,
                      phone: f.get("phone"),
                      photo,
                    },
                    "PUT",
                  ),
                );
                notify("Profile updated.");
              } catch (e) {
                notify(errorText(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <label>
              Phone
              <input
                name="phone"
                type="tel"
                defaultValue={identity.phone}
                maxLength={32}
              />
            </label>
            <label>
              Profile photograph
              <input
                type="file"
                name="photo"
                accept="image/jpeg,image/png,image/webp"
              />
            </label>
            {identity.photo && (
              <label>
                <input type="checkbox" name="remove" /> Remove photo
              </label>
            )}
            <button disabled={busy} className="solid">
              Update contact details
            </button>
            <p role="status">{notice}</p>
          </form>
        </details>
        {staff && <ProfessionalProfile orgId={org.id} />}
        {!staff && (
          <div className="chips">
            {[
              "Attendance",
              "Leave",
              "Assignments",
              "Meetings",
              "Payroll",
              "HR Helpdesk",
            ].map((x) => (
              <button key={x} onClick={() => go(x)}>
                {x}
              </button>
            ))}
          </div>
        )}
      </div>
    );
  if (!data)
    return <div className="skeleton">Loading organization records…</div>;
  const items = data.applications.filter((a) =>
    [a.name, a.job, a.email, a.status, ...a.skills]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const current = items.find((a) => a.id === selected) ?? items[0],
    match = current?.alignment;
  const dashboard = view === "Dashboard";
  return (
    <div className="talent">
      {header}
      <div className="row toolsLine">
        <small>
          Updated {new Date(data.as_of + "Z").toLocaleTimeString()} · Refreshes
          every minute
        </small>
        <div className="chips">
          <button onClick={() => go("Recruitment")}>Job openings</button>
          <button
            className="solid"
            onClick={() => {
              add(!adding);
              notify("");
            }}
          >
            <Plus />
            {adding ? "Cancel" : "Add candidates"}
          </button>
        </div>
      </div>
      {adding && (
        <form className="box" onSubmit={save}>
          <h2>Record applications</h2>
          {!data.jobs.length ? (
            <p>Publish an approved requisition to receive applications.</p>
          ) : (
            <>
              <label>
                Published opening
                <select name="job" required>
                  {data.jobs.map((j) => (
                    <option value={j.id} key={j.id}>
                      {j.title} · v{j.revision}
                    </option>
                  ))}
                </select>
              </label>
              <div className="fieldgrid">
                {[
                  "name",
                  "email",
                  "skills",
                  "years",
                  "education",
                  "location",
                ].map((field) => (
                  <label key={field}>
                    {field === "skills"
                      ? "Declared skills, comma separated"
                      : field === "years"
                        ? "Years of experience"
                        : field}
                    <input
                      name={field}
                      type={
                        field === "email"
                          ? "email"
                          : field === "years"
                            ? "number"
                            : "text"
                      }
                      min="0"
                      max="100"
                    />
                  </label>
                ))}
              </div>
              <label>
                Or import CSV instead (up to 100 applications)
                <input type="file" name="csv" accept=".csv" />
              </label>
              <small>
                Columns in order · name,email,skills,years,education,location ·
                Separate skills with semicolons
              </small>
              <label>
                <input required name="consent" type="checkbox" /> I have
                documented consent for each applicant to share these details for
                this job.
              </label>
              <button className="solid" disabled={busy}>
                Save applications
              </button>
            </>
          )}
        </form>
      )}
      {notice && <p role="status">{notice}</p>}
      {dashboard && (
        <>
          <div
            className="statgrid overviewStrip"
            role="group"
            aria-label="Recruitment overview"
          >
            {Object.entries(data.metrics).map(([k, v], i) => {
              const Icon = [
                BriefcaseBusiness,
                Users,
                Clock3,
                CalendarDays,
                ClipboardCheck,
                MessageSquareText,
                Scale,
                FileCheck2,
                UserPlus,
                Timer,
              ][i % 10];
              return (
                <button
                  className="box stat"
                  key={k}
                  onClick={() =>
                    go(
                      [
                        "Recruitment",
                        "Candidates",
                        "Candidates",
                        "Interviews",
                        "Interviews",
                        "Interviews",
                        "Assessments",
                        "Offers",
                        "Onboarding",
                        "Offers",
                      ][i],
                    )
                  }
                >
                  <Icon aria-hidden="true" />
                  <ArrowUpRight className="statOpen" aria-hidden="true" />
                  <strong>{v ?? "—"}</strong>
                  <span>{k}</span>
                </button>
              );
            })}
          </div>
          <div className="split breakdown">
            <Bars
              title="Applications by stage"
              data={data.stages}
              choose={(stage) => {
                search(stage);
                document
                  .getElementById("candidate-list")
                  ?.scrollIntoView({ block: "start" });
              }}
            />
            <Bars
              title="Open headcount by department"
              data={data.departments}
            />
          </div>
        </>
      )}
      {dashboard && <Workday key={org.id} orgId={org.id} recent={recent} />}
      <section id="candidate-list" className="box">
        <div className="row">
          <h2>
            {dashboard ? "Recent applications" : "Candidate records"} ·{" "}
            {items.length}
          </h2>
          <label className="talentSearch">
            <Search />
            <input
              placeholder="Search name, job, skill or stage"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </label>
        </div>
        {query && (
          <button className="link" onClick={() => search("")}>
            Clear filter
          </button>
        )}
        {!items.length && (
          <p className="quiet">
            {query
              ? "No applications match this search."
              : "No applications yet. Add candidates to a published opening to start tracking their progress."}
          </p>
        )}
        {items.slice(0, dashboard ? 6 : undefined).map((a) => (
          <button
            key={a.id}
            className="candidateRow"
            aria-pressed={current?.id === a.id}
            onClick={() => {
              select(a.id);
              document
                .getElementById("assessment")
                ?.scrollIntoView({ block: "center" });
            }}
          >
            <b>
              <i aria-hidden="true">{a.name[0]}</i>
              {a.name}
            </b>
            <span>{a.job}</span>
            <span className="stagePill">{readable(a.offer || a.status)}</span>
            <small>{date(a.updated)}</small>
          </button>
        ))}
      </section>
      {current && (
        <section id="assessment" className="box" key={current.id}>
          <div className="person">
            <b className="monogram">{current.name[0]}</b>
            <div>
              <h2>{current.name}</h2>
              {current.email}
              <p>
                {current.job} · {current.years} years reported ·{" "}
                {current.education || "Education unverified"}
              </p>
            </div>
          </div>
          <div className="person">
            <strong
              className="ring"
              style={{
                background:
                  "conic-gradient(var(--blue) " +
                  (match?.coverage || 0) +
                  "%,var(--border) 0)",
              }}
            >
              <span>
                {match?.coverage == null ? "—" : match.coverage + "%"}
              </span>
            </strong>
            <div>
              <h2>Declared skill alignment</h2>
              <p>
                {match
                  ? "Job revision " +
                    current.version +
                    " · Equal weight per listed skill. Verify claims before review."
                  : "No matching job revision recorded. Review the original evidence."}
              </p>
              <small>
                Exact declared matches ÷ distinct job skills. No hiring
                prediction.
              </small>
            </div>
          </div>
          {match && (
            <div className="split">
              <div>
                <b>Matched</b>
                <p>{match.matched.join(", ") || "None documented"}</p>
              </div>
              <div>
                <b>Needs verification</b>
                <p>
                  {match.unverified.join(", ") ||
                    "No outstanding skill entries"}
                </p>
              </div>
            </div>
          )}
          <p>
            Reported experience · {current.years} years{" "}
            {current.minimum != null && " / " + current.minimum + " minimum"} ·
            Verify role relevance
          </p>
          {view === "Resume Analyzer" && (
            <Evidence key={org.id + ":" + current.id} id={current.id} />
          )}
          {current.rounds.map((r, i) => (
            <details key={i}>
              <summary>
                Round {i + 1} · {date(r.start)} · {r.status}{" "}
                {r.score != null && " · " + r.score + "%"}
              </summary>
              {r.ratings.map((v, j) => (
                <div key={j}>
                  <b>
                    {["Role skills", "Problem solving", "Communication"][j]} ·{" "}
                    {v}/5
                  </b>
                  <progress max={5} value={v} />
                  <p>{r.evidence[j]}</p>
                </div>
              ))}
              {r.ratings.length > 0 && (
                <small>
                  Reviewer ratings added together and divided by 15. Equal
                  weighting.
                </small>
              )}
            </details>
          ))}
          <div className="chips">
            <button className="solid" onClick={() => go("Interviews")}>
              Manage interviews
            </button>
            <button
              onClick={() =>
                ask(
                  "Draft structured, job-related interview questions for " +
                    current.job +
                    " covering " +
                    (match?.unverified.join(", ") || "role requirements") +
                    ". Ask for missing criteria.",
                )
              }
            >
              Draft interview questions
            </button>
            <button onClick={() => go("Offers")}>Review offers</button>
            {current.rounds.some((r) => r.ratings.length > 0) &&
              current.alignment && (
                <details>
                  <summary>Prepare interview review</summary>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const text = new FormData(e.currentTarget).get("notes");
                      ask(
                        "Summarize the supplied redacted interviewer evidence against the job criteria. Cite exact excerpts, distinguish missing information and suggest verification questions only. Do not assign scores, rank applicants or make a hiring decision.\n" +
                          text,
                      );
                    }}
                  >
                    <label>
                      Check and redact the evidence before sharing with the
                      hosted model
                      <textarea
                        name="notes"
                        rows={8}
                        required
                        maxLength={8000}
                        defaultValue={[
                          "Role: " + current.job + " v" + current.version,
                          "Criteria: " +
                            [
                              ...current.alignment.matched,
                              ...current.alignment.unverified,
                            ].join(", "),
                          ...current.rounds.map((r, i) =>
                            r.evidence.length
                              ? "Round " +
                                (i + 1) +
                                ": " +
                                r.evidence.join(" / ")
                              : "",
                          ),
                        ]
                          .join("\n")
                          .slice(0, 8000)}
                      />
                    </label>
                    <label>
                      <input type="checkbox" required /> Approved for external
                      processing
                    </label>
                    <button className="solid">
                      Summarize evidence with AI
                    </button>
                  </form>
                </details>
              )}
          </div>
          <small>
            Only an authorized human reviewer can advance an application.
          </small>
        </section>
      )}
    </div>
  );
}

function Evidence({ id }: { id: string }) {
  const { activeOrg, api } = useSpace();
  const [authorized, authorize] = useState(false);
  const [text, set] = useState(""),
    [quotes, show] = useState<{ quote: string; category: string }[]>([]),
    [notice, report] = useState(""),
    [busy, wait] = useState(false);
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        wait(true);
        report("");
        show([]);
        try {
          const r = await api(
            "/organizations/" +
              activeOrg!.id +
              "/talent/applications/" +
              id +
              "/evidence",
            { text, consent: true },
          );
          show(r.evidence);
          report(
            r.evidence.length
              ? "Review each quotation against the source. These suggestions do not change scores."
              : "No verifiable quotations returned.",
          );
        } catch (e) {
          report(errorText(e));
        } finally {
          wait(false);
        }
      }}
    >
      <h2>Resume evidence</h2>
      <p>
        Use synthetic or approved redacted text only. Remove names, contact
        details and personal characteristics. Text is sent to the configured
        provider and is not saved to this record.
      </p>
      <input
        type="file"
        accept=".pdf,.txt"
        disabled={busy}
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          authorize(false);
          set("");
          show([]);
          report("");
          e.currentTarget.value = "";
          const lower = file.name.toLowerCase();
          if (lower.endsWith(".pdf")) {
            if (file.size > 5 * 1024 * 1024) {
              report("PDF must be 5 MB or smaller.");
              return;
            }
            wait(true);
            report("Extracting text from PDF for review...");
            show([]);
            try {
              const form = new FormData();
              form.append("file", file);
              const { API_ORIGIN } = await import("./apiOrigin");
              const res = await fetch(
                API_ORIGIN +
                  "/api/v1/organizations/" +
                  activeOrg!.id +
                  "/talent/extract-pdf",
                {
                  method: "POST",
                  headers: {
                    Authorization:
                      "Bearer " + (localStorage.getItem("hr_token") || ""),
                  },
                  body: form,
                },
              );
              const payload = await res.json().catch(() => ({}));
              if (!res.ok) {
                throw new Error(
                  payload?.detail || "Could not extract text from PDF.",
                );
              }
              set(String(payload.text || ""));
              report(
                `Extracted ${payload.pages} page${payload.pages === 1 ? "" : "s"} in memory (not stored).${payload.truncated ? " Truncated to 9,000 characters." : ""} Review and remove personal details before authorizing AI evidence extraction.`,
              );
            } catch (err) {
              report(errorText(err));
            } finally {
              wait(false);
            }
            return;
          }
          if (file.size > 36000 || !lower.endsWith(".txt")) {
            report(
              "Upload a text-based .pdf (up to 5 MB) or .txt resume (up to 36 KB).",
            );
            return;
          }
          wait(true);
          try {
            set((await file.text()).slice(0, 9000));
          } catch {
            report("Unable to read file.");
            return;
          } finally {
            wait(false);
          }
          show([]);
          report(
            "Loaded plain text resume. Review and remove personal details before extraction.",
          );
        }}
      />
      <textarea
        aria-label="Redacted resume"
        rows={6}
        required
        minLength={30}
        maxLength={9000}
        disabled={busy}
        value={text}
        onChange={(e) => {
          authorize(false);
          set(e.target.value);
          show([]);
        }}
      />
      <label>
        <input
          checked={authorized}
          onChange={(e) => authorize(e.target.checked)}
          type="checkbox"
          required
          disabled={busy}
        />{" "}
        Authorized for external processing
      </label>
      <button disabled={busy} className="solid">
        {busy ? "Extracting..." : "Extract evidence"}
      </button>
      <p role="status">{notice}</p>
      {quotes.map((q, i) => (
        <div key={i}>
          <b>{q.category}</b>
          <p>{q.quote}</p>
          <button
            type="button"
            onClick={() => show(quotes.filter((_, j) => i !== j))}
          >
            Discard quotation
          </button>
        </div>
      ))}
    </form>
  );
}

function Workday({
  orgId,
  recent,
}: {
  orgId: string;
  recent?: { page: string; text: string; at: string }[];
}) {
  const { api, go } = useSpace();
  const [time, setTime] = useState<string>(),
    [leave, setLeave] = useState<string>();
  useEffect(() => {
    let active = true;
    const base = "/organizations/" + orgId;
    const load = () => {
      void api(base + "/attendance?offset=0")
        .then((r) => {
          if (active) setTime(r.open ? "Clocked in" : "Clocked out");
        })
        .catch(() => {
          if (active) setTime("Unavailable");
        });
      void api(base + "/leave?year=" + new Date().getUTCFullYear())
        .then((r) => {
          if (active)
            setLeave(
              r.policy ? r.policy.remaining + " days left" : "No policy set",
            );
        })
        .catch(() => {
          if (active) setLeave("Unavailable");
        });
    };
    load();
    const id = setInterval(() => {
      if (!document.hidden) load();
    }, 60000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [orgId]);
  return (
    <div className="split workday">
      <section className="box">
        <h2>My workday</h2>
        <button onClick={() => go("Attendance")}>
          <Clock3 />
          Attendance<strong>{time ?? "Loading..."}</strong>
          <ArrowUpRight />
        </button>
        <button onClick={() => go("Leave")}>
          <CalendarDays />
          Paid leave<strong>{leave ?? "Loading..."}</strong>
          <ArrowUpRight />
        </button>
      </section>
      <section className="box">
        <div className="row">
          <h2>Recent activity</h2>
          <button onClick={() => go("Employees")}>
            Directory <ArrowUpRight />
          </button>
        </div>
        {recent?.length ? (
          recent.slice(0, 3).map((item, i) => (
            <button key={i} onClick={() => go(item.page)}>
              {item.text}
              <small>{new Date(item.at).toLocaleDateString()}</small>
            </button>
          ))
        ) : (
          <p className="quiet">No recent updates to display.</p>
        )}
      </section>
    </div>
  );
}
