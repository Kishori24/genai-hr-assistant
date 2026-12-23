import {
  ArrowUp,
  ArrowUpRight,
  FileSearch,
  ScanLine,
  Mic,
  BriefcaseBusiness,
  UserRound,
  BookOpen,
  Route,
  Wallet,
  MessageCircle,
  Files,
  Sparkles,
  Clock3,
  ChevronRight,
} from "lucide-react";
import {
  Panel,
  LinkTo,
  Empty,
  useSpace,
  progress,
  date,
  download,
} from "./shared";
const actions = [
  ["Resume Analyzer", FileSearch, "Resume Analyzer", "#2563eb"],
  ["ATS Score", ScanLine, "ATS Score", "#7c3aed"],
  ["Interview Questions", Mic, "Interview Prep", "#0891b2"],
  [
    "Job Description Generator",
    BriefcaseBusiness,
    "Job Description Generator",
    "#d97706",
  ],
  ["Candidate Profile", UserRound, "Profile", "#059669"],
  [
    "HR Policies",
    BookOpen,
    "Help me understand a workplace policy. Ask me for the policy text.",
    "#db4773",
  ],
  [
    "Learning Roadmap",
    Route,
    "Build a learning roadmap for my next role.",
    "#6366f1",
  ],
  [
    "Salary Insights",
    Wallet,
    "Help me compare compensation and prepare for a salary discussion.",
    "#0d9488",
  ],
] as const;
export function Recent({ all = false }) {
  const { local, ask, save } = useSpace();
  return (
    <Panel
      title={all ? "Conversation history" : "Recent conversations"}
      action={!all && <LinkTo page="History" />}
    >
      {local.chats.slice(0, all ? undefined : 3).map((c) => (
        <div className="line" key={c.id}>
          <MessageCircle />
          <button onClick={() => ask("", c.id)}>{c.title}</button>
          <small>{date(c.date)}</small>
          {all && (
            <button
              className="link"
              onClick={() =>
                save({ chats: local.chats.filter((x) => x !== c) })
              }
            >
              Remove
            </button>
          )}
        </div>
      ))}
      {!local.chats.length && (
        <Empty>Start a chat to keep it here on this device.</Empty>
      )}
    </Panel>
  );
}
export function Home() {
  const { user, profile, local, go, ask } = useSpace();
  const hour = new Date().getHours();
  const pct = progress(profile, local);
  const events = [
    { title: "Profile updated", date: Date.parse(profile.updated_at) },
    ...local.chats.map((c) => ({ title: c.title, date: c.date })),
    ...local.docs.map((d) => ({ title: d.file.name, date: d.date })),
  ].sort((a, b) => b.date - a.date);
  return (
    <>
      <div className="welcome">
        <div className="waves">
          {Array.from({ length: 27 }, (_, i) => (
            <i
              key={i}
              style={{ transform: "rotate(" + (-24 + i * 2.6) + "deg)" }}
            />
          ))}
        </div>
        <h1>
          Good {hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"},{" "}
          {user.full_name.trim().split(/\s/)[0]}
          <span>.</span>
        </h1>
        <p>What would you like me to help you with today?</p>
        <form
          className="ask"
          onSubmit={(e) => {
            e.preventDefault();
            const q = String(new FormData(e.currentTarget).get("q")).trim();
            if (q) ask(q);
          }}
        >
          <Sparkles />
          <input
            name="q"
            aria-label="What would you like me to help you with today?"
            placeholder="Ask Orgix anything…"
            required
            maxLength={10000}
          />
          <button className="solid" aria-label="Ask Orgix">
            <ArrowUp />
          </button>
        </form>
      </div>
      <h2>Quick actions</h2>
      <div className="actions">
        {actions.map(([title, Icon, target, color], i) => (
          <button
            key={title}
            onClick={() => (i < 5 ? go(target) : ask(target))}
          >
            <span style={{ color, background: color + "16" }}>
              <Icon />
            </span>
            {title}
            <ArrowUpRight />
          </button>
        ))}
      </div>
      <div className="grid">
        <Recent />
        <Panel title="Recent documents" action={<LinkTo page="Documents" />}>
          {local.docs.slice(0, 3).map((d) => (
            <div className="line" key={d.id}>
              <Files />
              <button onClick={() => download(d.file, d.file.name)}>
                {d.file.name}
              </button>
              <small>{date(d.date)}</small>
            </div>
          ))}
          {!local.docs.length && (
            <Empty>Upload your first resume or certificate in Documents.</Empty>
          )}
        </Panel>
        <Panel title="AI suggestions">
          {[
            "Create a resume outline",
            "Practice behavioral interview questions",
            "Build a learning roadmap for " +
              (profile.skills[0] || "a new role"),
          ].map((q) => (
            <button className="line" key={q} onClick={() => ask(q)}>
              <Sparkles />
              {q}
              <ChevronRight />
            </button>
          ))}
        </Panel>
        <Panel title="Activity timeline">
          {events.slice(0, 4).map((e, i) => (
            <div key={i} className="line">
              <Clock3 />
              <span>{e.title}</span>
              <small>{date(e.date)}</small>
            </div>
          ))}
          <button className="link" onClick={() => go("Profile")}>
            Profile {pct}% complete <ArrowUpRight />
          </button>
        </Panel>
      </div>
    </>
  );
}
