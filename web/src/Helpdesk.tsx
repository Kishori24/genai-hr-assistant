import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Panel, errorText, useSpace } from "./shared";

type Article = { id: string; title: string; version: number; content: string };
type Match = Omit<Article, "content"> & { line: number; excerpt: string };
type Ticket = {
  id: string;
  question: string;
  answer: string | null;
  name?: string;
};
type WindowDates = { effective_on: string | null; expires_on: string | null };
type Desk = {
  history?: (Article & WindowDates & { slug: string })[];
  proposals?: (Omit<Article, "version"> &
    WindowDates & { mine: boolean; expected_version: number })[];
  owner: boolean;
  reviewer: boolean;
  review_required: boolean;
  articles: Article[];
  queue: Ticket[];
  mine: Ticket[];
  staff: boolean;
};

export default function Helpdesk({ initial }: { initial: string }) {
  const { activeOrg, api, go } = useSpace();
  const path = "/organizations/" + activeOrg?.id + "/helpdesk";
  const [desk, setDesk] = useState<Desk | null>(null);
  const [query, setQuery] = useState(initial);
  const [results, setResults] = useState<Match[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [checked, setChecked] = useState("");
  const [generation, reset] = useState(0);
  const [edit, setEdit] = useState<Article | null>(null);

  useEffect(() => {
    if (!activeOrg) return;
    let live = true;
    Promise.all([
      api(path),
      initial ? api(path + "/search", { text: initial }) : null,
    ])
      .then(([data, search]) => {
        if (live) {
          setDesk(data);
          setChecked(search?.checked_at ?? "");
          setResults(search?.matches ?? null);
        }
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [path]);

  async function run(route = "", body?: object, notice = "") {
    if (busy) return;
    setBusy(true);
    setSuccess("");
    setError("");
    try {
      if (route === "/search") {
        setResults(null);
        const result = await api(path + route, body);
        setChecked(result.checked_at);
        setResults(result.matches);
        return;
      }
      if (route) await api(path + route, body);
      setSuccess(notice);
      setResults(null);
      if (route === "/requests") setQuery("");
      if (route === "/articles" || route === "/proposals") {
        setEdit(null);
        reset((n) => n + 1);
      }
      setDesk(await api(path));
    } catch (e) {
      if ([403, 404].includes((e as { status: number }).status)) {
        setDesk(null);
        setResults(null);
        setEdit(null);
      }
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  if (!activeOrg)
    return (
      <Panel title="HR Helpdesk">
        <button onClick={() => go("Organization")}>
          Choose an organization
        </button>
      </Panel>
    );
  return (
    <div className="leave-page desk">
      <div className="row">
        <div>
          <h1>HR Helpdesk</h1>
          <small>{activeOrg.name} · Employee support</small>
        </div>
        <button
          aria-label="Refresh helpdesk"
          disabled={busy}
          onClick={() => void run()}
        >
          <RefreshCw />
        </button>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="org-success">
          {success}
        </p>
      )}
      {!desk && !error && <div className="skeleton">Opening helpdesk…</div>}
      {desk && (
        <>
          <Panel title="Find a policy">
            <form
              className="rec-form"
              onSubmit={(e) => {
                e.preventDefault();
                void run("/search", { text: query });
              }}
            >
              <label>
                Ask about company policies
                <textarea
                  disabled={busy}
                  required
                  minLength={2}
                  maxLength={2000}
                  value={query}
                  placeholder="How do I claim travel expenses?"
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setResults(null);
                  }}
                />
              </label>
              <button className="solid" disabled={busy}>
                Search policies
              </button>
            </form>
            {results && checked && (
              <small>
                Veymant policy library / Checked{" "}
                {new Date(checked).toLocaleString()}
              </small>
            )}
            {results && (
              <div aria-live="polite">
                {results.length ? (
                  <h3>Matching passages</h3>
                ) : (
                  <p>No matching passage in the current policies.</p>
                )}
                {results.map((r) => (
                  <blockquote key={r.id + ":" + r.line}>
                    {r.excerpt}
                    <small>
                      {r.title} · Version {r.version} · Line {r.line}
                    </small>
                  </blockquote>
                ))}
                <p>
                  Need help? Sending shares your name and question with this
                  organization's owners, admins and HR. Keep sensitive
                  information out of this queue.
                </p>
                <button
                  disabled={busy}
                  onClick={() =>
                    void run(
                      "/requests",
                      { text: query },
                      "Question sent to staff.",
                    )
                  }
                >
                  Send question to staff
                </button>
              </div>
            )}
          </Panel>
          {desk.staff && (
            <Panel title={"Staff inbox · " + desk.queue.length}>
              {!desk.queue.length && <p>No questions awaiting a response.</p>}
              {desk.queue.map((t) => (
                <article key={t.id}>
                  <b>{t.name}</b>
                  <p>{t.question}</p>
                  <form
                    className="rec-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void run(
                        "/requests/" + t.id + "/answer",
                        { text: new FormData(e.currentTarget).get("text") },
                        "Reply sent.",
                      );
                    }}
                  >
                    <label>
                      Reply to {t.name}
                      <textarea
                        required
                        minLength={2}
                        maxLength={2000}
                        name="text"
                      />
                    </label>
                    <button className="solid" disabled={busy}>
                      Send reply
                    </button>
                  </form>
                </article>
              ))}
            </Panel>
          )}
          <Panel title="My questions">
            {!desk.mine.length && (
              <p>Questions you send to staff will appear here.</p>
            )}
            {desk.mine.map((t) => (
              <article key={t.id}>
                <b>{t.question}</b>
                <p>{t.answer || "Waiting for staff"}</p>
              </article>
            ))}
          </Panel>
          {desk.staff && desk.history && (
            <Panel title="Policy review">
              <p>
                {desk.review_required
                  ? "A different owner or administrator must approve each publication."
                  : "Staff can publish directly or request review."}
              </p>
              {desk.owner && !desk.review_required && (
                <button
                  disabled={busy}
                  onClick={() => {
                    if (
                      window.confirm(
                        "Require independent approval for all future publications? This setting cannot be turned off here. Make sure another administrator is available.",
                      )
                    )
                      void run(
                        "/require-review",
                        {},
                        "Independent review enabled.",
                      );
                  }}
                >
                  Require independent review
                </button>
              )}
              {desk.proposals?.map((p) => (
                <article key={p.id}>
                  <b>
                    {p.title} / Proposed version {p.expected_version + 1}
                  </b>
                  <p>
                    From {p.effective_on || "approval"} until{" "}
                    {p.expires_on || "no expiry"} (UTC)
                  </p>
                  <p style={{ whiteSpace: "pre-wrap" }}>{p.content}</p>
                  <div className="leave-bar">
                    {desk.reviewer && !p.mine && (
                      <button
                        className="solid"
                        disabled={busy}
                        onClick={() => {
                          if (
                            confirm(
                              "Approve this version for all active employees?",
                            )
                          )
                            void run(
                              "/proposals/" + p.id + "/approve",
                              {},
                              "Version approved.",
                            );
                        }}
                      >
                        Approve version
                      </button>
                    )}
                    {(desk.reviewer || p.mine) && (
                      <button
                        disabled={busy}
                        onClick={() => {
                          if (confirm("Discard this proposal?"))
                            void run(
                              "/proposals/" + p.id + "/dismiss",
                              {},
                              "Proposal dismissed.",
                            );
                        }}
                      >
                        {p.mine ? "Withdraw" : "Dismiss"}
                      </button>
                    )}
                  </div>
                </article>
              ))}
              <details>
                <summary>Publication history ({desk.history.length})</summary>
                {desk.history.map((a, i, list) => (
                  <article key={a.id}>
                    <b>
                      {a.title} / v{a.version}
                    </b>
                    <p>
                      From {a.effective_on || "publication"} until{" "}
                      {a.expires_on || "no expiry"} (UTC), unless superseded
                    </p>
                    <p>{a.content}</p>
                    {list[i - 1]?.slug !== a.slug && (
                      <button disabled={busy} onClick={() => setEdit(a)}>
                        Revise latest version
                      </button>
                    )}
                  </article>
                ))}
              </details>
            </Panel>
          )}
          <Panel title="Company policies">
            {!desk.articles.length && <p>No policies published yet.</p>}
            {desk.articles.map((a) => (
              <details key={a.id}>
                <summary>
                  {a.title} · Version {a.version}
                </summary>
                <p>{a.content}</p>
                {desk.staff &&
                  (!desk.history ||
                    desk.history.some(
                      (h, i, list) =>
                        h.id === a.id && list[i - 1]?.slug !== h.slug,
                    )) && (
                    <button disabled={busy} onClick={() => setEdit(a)}>
                      Revise policy
                    </button>
                  )}
              </details>
            ))}
            {desk.staff && (
              <form
                className="rec-form"
                key={(edit?.id ?? "new") + generation}
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  const review =
                    desk.review_required ||
                    (e.nativeEvent as SubmitEvent).submitter?.getAttribute(
                      "value",
                    ) === "review";
                  if (
                    review ||
                    window.confirm(
                      "Publish this policy to all active employees of " +
                        activeOrg.name +
                        "?",
                    )
                  )
                    void run(
                      review ? "/proposals" : "/articles",
                      {
                        effective_on: data.get("effective_on") || null,
                        expires_on: data.get("expires_on") || null,
                        title: data.get("title"),
                        content: data.get("content"),
                        expected_version: edit?.version ?? 0,
                      },
                      review ? "Sent for review." : "Policy published.",
                    );
                }}
              >
                <h3>{edit ? "Revise policy" : "New policy"}</h3>
                <label>
                  Policy title
                  <input
                    name="title"
                    required
                    minLength={2}
                    maxLength={120}
                    readOnly={!!edit}
                    defaultValue={edit?.title}
                  />
                </label>
                <label>
                  Policy text
                  <textarea
                    required
                    rows={6}
                    maxLength={16000}
                    name="content"
                    defaultValue={edit?.content}
                  />
                </label>
                {desk.history && (
                  <>
                    <label>
                      Import plain text (.txt)
                      <input
                        type="file"
                        accept=".txt,text/plain"
                        onChange={async (e) => {
                          const file = e.currentTarget.files?.[0];
                          const field =
                            e.currentTarget.form?.elements.namedItem(
                              "content",
                            ) as HTMLTextAreaElement;
                          if (!file) return;
                          try {
                            if (file.size > 64000)
                              throw Error("File exceeds 64 KB.");
                            const text = new TextDecoder("utf-8", {
                              fatal: true,
                            }).decode(await file.arrayBuffer());
                            if (
                              !text.trim() ||
                              text.length > 16000 ||
                              text.includes(String.fromCharCode(0))
                            )
                              throw Error(
                                "Choose plain text up to 16,000 characters.",
                              );
                            if (
                              !field.value ||
                              confirm("Replace the editor text?")
                            )
                              field.value = text;
                            setError("");
                          } catch (err) {
                            setError(errorText(err));
                          }
                        }}
                      />
                    </label>
                    <div className="rec-form-grid">
                      <label>
                        Effective from (UTC)
                        <input type="date" name="effective_on" />
                      </label>
                      <label>
                        First inactive day (UTC)
                        <input type="date" name="expires_on" />
                      </label>
                    </div>
                    <small>
                      Blank dates mean immediate publication on approval and no
                      expiry. A newer effective version replaces earlier
                      versions permanently.
                    </small>
                  </>
                )}
                <div className="leave-bar">
                  {!desk.review_required && (
                    <button className="solid" disabled={busy}>
                      Publish policy
                    </button>
                  )}
                  {desk.history && (
                    <button value="review" disabled={busy}>
                      Submit for review
                    </button>
                  )}
                  {edit && (
                    <button
                      disabled={busy}
                      type="button"
                      onClick={() => setEdit(null)}
                    >
                      Cancel revision
                    </button>
                  )}
                </div>
              </form>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
