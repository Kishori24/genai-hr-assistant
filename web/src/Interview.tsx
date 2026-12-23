import { useEffect, useState } from "react";
import { useSpace, errorText, Panel, Empty } from "./shared";
type Session = {
  id: string;
  job_position: string;
  status: string;
  questions: { id: string; text: string }[];
  answers?: { question_id: string; text: string }[];
  overall_score: number;
  scores?: Record<string, number>;
};
export default function Interview() {
  const { api, profile } = useSpace();
  const [history, list] = useState<Session[]>([]),
    [session, open] = useState<Session>(),
    [busy, wait] = useState(false),
    [error, report] = useState("");
  const [role, set] = useState(""),
    [level, choose] = useState("Mid-level"),
    [answer, edit] = useState("");
  const root = "/interviews/";
  const reload = async () =>
    list((await api(root + "candidate/" + profile.id)).reverse());
  async function run(action: () => Promise<unknown>) {
    wait(true);
    report("");
    try {
      await action();
    } catch (e) {
      report(errorText(e));
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    void run(reload);
  }, []);
  async function resume(s: Session) {
    const path = root + s.id;
    const detail =
      s.status === "scheduled"
        ? { ...s, ...(await api(path + "/start", {})) }
        : await api(path);
    if (!detail.questions?.length && detail.status !== "completed")
      throw Error("No questions returned. Please retry.");
    open(detail);
    edit("");
  }
  async function start() {
    const created = await api(root + "create", {
      candidate_id: profile.id,
      job_position: level + " " + role.trim(),
      interview_type: "mixed",
    });
    await reload();
    await resume(created);
  }
  const q = session?.questions?.find(
    (q) =>
      !session.answers?.some((a) => String(a.question_id) === String(q.id)),
  );
  async function next() {
    if (!session) return;
    const path = root + session.id;
    if (q) {
      const a = { question_id: String(q.id), answer: answer.trim() };
      await api(path + "/answer", a);
      open({
        ...session,
        answers: [
          ...(session.answers || []),
          { question_id: a.question_id, text: a.answer },
        ],
      });
      edit("");
    } else {
      open({ ...session, ...(await api(path + "/complete", {})) });
      await reload();
    }
  }
  return (
    <>
      <h1>Interview prep</h1>
      {error && <p role="alert">{error}</p>}
      <div className="grid">
        {!session ? (
          <Panel title="Start a mock interview">
            <label>
              Target role
              <input
                list="roles"
                value={role}
                maxLength={220}
                placeholder="Product designer"
                onChange={(e) => set(e.target.value)}
              />
            </label>
            <datalist id="roles">
              {[
                "Software engineer",
                "HR manager",
                "Product designer",
                "Data analyst",
              ].map((r) => (
                <option key={r}>{r}</option>
              ))}
            </datalist>
            <label>
              Experience level
              <select value={level} onChange={(e) => choose(e.target.value)}>
                {["Entry-level", "Mid-level", "Senior", "Lead"].map((l) => (
                  <option key={l}>{l}</option>
                ))}
              </select>
            </label>
            <button
              className="solid"
              disabled={busy || !role.trim()}
              onClick={() => run(start)}
            >
              Start AI interview
            </button>
            <p>
              Questions and feedback require a connected AI provider. Resume a
              scheduled session from history.
            </p>
          </Panel>
        ) : (
          <Panel
            title={session.job_position}
            action={
              <button disabled={busy} onClick={() => open(undefined)}>
                Close
              </button>
            }
          >
            {session.status === "completed" ? (
              <>
                <h2>Mock feedback · {session.overall_score}%</h2>
                {["technical", "communication"].map((k) => (
                  <p key={k}>
                    {k} · {session.scores?.[k] ?? "—"} / 100
                  </p>
                ))}
                {session.questions.map((q) => (
                  <details key={q.id}>
                    <summary>{q.text}</summary>
                    <p>
                      {
                        session.answers?.find(
                          (a) => a.question_id === String(q.id),
                        )?.text
                      }
                    </p>
                  </details>
                ))}
              </>
            ) : (
              <>
                {q && (
                  <label>
                    {q.text}
                    <textarea
                      rows={7}
                      maxLength={10000}
                      value={answer}
                      onChange={(e) => edit(e.target.value)}
                    />
                  </label>
                )}
                <button
                  className="solid"
                  disabled={busy || (!!q && !answer.trim())}
                  onClick={() => run(next)}
                >
                  {q ? "Submit answer" : "Get feedback"}
                </button>
              </>
            )}
          </Panel>
        )}
        <Panel title="Past interviews">
          {busy ? (
            <p>Loading…</p>
          ) : history.length ? (
            history.map((s) => (
              <button
                className="line"
                key={s.id}
                onClick={() => run(() => resume(s))}
              >
                <span>{s.job_position}</span>
                {s.status.replace("_", " ")}
              </button>
            ))
          ) : (
            <Empty>Your sessions will appear here.</Empty>
          )}
        </Panel>
      </div>
      <Panel title="Self-guided practice">
        <p>
          Describe a difficult decision you made as a {role || "team member"}.
          What alternatives did you consider?
        </p>
        <details>
          <summary>Review your answer</summary>
          <p>
            Explain the trade-off, your own contribution, the outcome and what
            you learned. Try a second time in under two minutes.
          </p>
        </details>
      </Panel>
    </>
  );
}
