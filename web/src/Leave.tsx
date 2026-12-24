import { useState, useEffect, useRef, FormEvent } from "react";
import { CalendarDays, Sparkles, RefreshCw } from "lucide-react";
import { Panel, useSpace, errorText } from "./shared";

type Range = {
  start_date: string;
  end_date: string;
  days: number;
  kind: "paid" | "unpaid";
};
type Entry = Range & {
  id: string;
  status: "pending" | "approved" | "cancelled" | "rejected";
  name?: string;
};
type Source = {
  title: string;
  version: number;
  allowance: number;
  excerpt: string;
  active: boolean;
};
type Plan = Range & {
  source?: Source;
  token: string;
  request_id: string;
  remaining: number;
  pending: number;
};
type Overview = {
  working_days?:number[];
  rule?: Source | { error: string } | null;
  can_configure: boolean;
  can_review: boolean;
  today: string;
  queue: Entry[];
  mine: Entry[];
  policy: null | {
    source_version?: number | null;
    allowance: number;
    holidays: string[];
    locked: boolean;
    revision: number;
    remaining: number;
    pending: number;
  };
};
const thisYear = new Date().getUTCFullYear();
function dates(item: Range) {
  const fmt = (s: string) =>
    new Date(s + "T00:00:00Z").toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      timeZone: "UTC",
    });
  return (
    fmt(item.start_date) +
    (item.end_date === item.start_date ? "" : " – " + fmt(item.end_date))
  );
}
function details(item: Range) {
  return (
    item.days + " " + item.kind + " working day" + (item.days === 1 ? "" : "s")
  );
}

export default function Leave({ initial }: { initial: string }) {
  const { api, activeOrg, go, orgsLoading } = useSpace();
  const [year, setYear] = useState(thisYear);
  const [data, setData] = useState<Overview | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [prompt, setPrompt] = useState(initial);
  const [manual, setManual] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirm, setConfirm] = useState("");
  const seq = useRef(0);
  const path = "/organizations/" + activeOrg?.id + "/leave";
  const policy = data?.policy;
  const week = (data?.working_days ?? [0,1,2,3,4]).map(d=>["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][d]).join(", ");
  const rule = data?.rule && "version" in data.rule ? data.rule : null;
  const linked = !!policy?.source_version;
  const canRebind = rule && !rule.active;
  const first = useRef(true);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    setConfirm("");
    try {
      await action();
    } catch (e) {
      setError(errorText(e));
      const status = (e as { status?: number }).status;
      if (status === 403 || status === 404) {
        setData(null);
        setPlan(null);
      }
      if (status === 409) setPlan(null);
    } finally {
      setBusy(false);
    }
  }
  async function refresh() {
    const overview: Overview = await api(path + "?year=" + year);
    setData(overview);
    setPlan(null);
  }
  useEffect(() => {
    if (!activeOrg) return;
    const request = ++seq.current;
    setBusy(true);
    setError("");
    setNotice("");
    setConfirm("");
    setData(null);
    setPlan(null);
    api(path + "?year=" + year)
      .then(async (view: Overview) => {
        if (seq.current !== request) return;
        setData(view);
        if (first.current && initial) {
          first.current = false;
          const preview = await api(path + "/preview", { prompt: initial });
          if (seq.current === request) setPlan(preview);
        }
      })
      .catch((e) => {
        if (seq.current === request) setError(errorText(e));
      })
      .finally(() => {
        if (seq.current === request) setBusy(false);
      });
    return () => {
      seq.current++;
    };
  }, [path, year]);

  if (!activeOrg)
    return orgsLoading ? (
      <div className="skeleton">Loading organization…</div>
    ) : (
      <Panel title="Leave">
        <p>Join or create an organization to manage time off.</p>
        <button onClick={() => go("Organization")}>Open Organization</button>
      </Panel>
    );

  function preview(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = manual
      ? Object.fromEntries(new FormData(e.currentTarget))
      : { prompt };
    void run(async () => {
      setPlan(await api(path + "/preview", body));
    });
  }
  function submit(p: Plan) {
    const { request_id, token, kind, start_date, end_date } = p;
    void run(async () => {
      const result = await api(path + "/requests", {
        request_id,
        token,
        kind,
        start_date,
        end_date,
      });
      setPlan(null);
      setPrompt("");
      const target = Number(start_date.slice(0, 4));
      if (target !== year) setYear(target);
      else await refresh();
      setNotice("Request recorded · " + result.status);
    });
  }
  function savePolicy(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const values = new FormData(e.currentTarget);
    const holidays = String(values.get("holidays"))
      .split(/[\s,]+/)
      .filter(Boolean);
    const bind =
      (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") ===
      "bind";
    if (!bind && !values.get("allowance")) {
      setError("Enter a manual allowance or approve the proposed rule.");
      return;
    }
    if (
      bind &&
      (!rule ||
        !window.confirm(
          "Approve " +
            rule.allowance +
            " paid days for " +
            year +
            " from version " +
            rule.version +
            "? Future versions require renewed approval.",
        ))
    )
      return;
    void run(async () => {
      await api(path + "/policy", {
        ...(bind && rule ? { source_version: rule.version } : {}),
        year,
        holidays,
        allowance:
          bind && rule ? rule.allowance : Number(values.get("allowance")),
        expected_working_days:data?.working_days,
        expected_revision: policy?.revision ?? 0,
      });
      await refresh();
      setNotice("Leave policy saved for " + year + ".");
    });
  }
  function action(row: Entry, verb: "approve" | "reject" | "cancel") {
    const key = row.id + verb;
    const label = verb[0].toUpperCase() + verb.slice(1);
    return confirm === key ? (
      <div className="leave-bar">
        <button
          className="solid"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await api(path + "/requests/" + row.id + "/" + verb, {});
              await refresh();
              setNotice("Request updated.");
            })
          }
        >
          Confirm {verb}
        </button>
        <button disabled={busy} onClick={() => setConfirm("")}>
          Back
        </button>
      </div>
    ) : (
      <button disabled={busy} onClick={() => setConfirm(key)}>
        {label}
      </button>
    );
  }
  function list(items: Entry[], review = false) {
    return items.length ? (
      items.map((r) => (
        <article className="leave-entry" key={r.id}>
          <div>
            <strong>{r.name || dates(r)}</strong>
            {r.name && <div>{dates(r)}</div>}
            <small>{details(r)}</small>
          </div>
          <div className="leave-bar">
            {review ? (
              <>
                {r.start_date >= data!.today && action(r, "approve")}
                {action(r, "reject")}
              </>
            ) : (
              <>
                <span
                  className={
                    "org-badge " + (r.status === "approved" ? "ok" : "")
                  }
                >
                  {r.status}
                </span>
                {(r.status === "pending" ||
                  (r.status === "approved" && r.start_date > data!.today)) &&
                  action(r, "cancel")}
              </>
            )}
          </div>
        </article>
      ))
    ) : (
      <p>
        {review
          ? "No requests awaiting your review."
          : "No requests for " + year + "."}
      </p>
    );
  }
  return (
    <div className="leave-page">
      <div className="row">
        <div>
          <h1>Leave</h1>
          <small>{activeOrg.name} · Calendar dates in UTC</small>
        </div>
        <div className="leave-bar">
          <select
            aria-label="Leave year"
            disabled={busy}
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
          >
            {[thisYear - 1, thisYear, thisYear + 1].map((y) => (
              <option key={y}>{y}</option>
            ))}
          </select>
          <button
            disabled={busy}
            aria-label="Refresh leave"
            onClick={() => void run(refresh)}
          >
            <RefreshCw />
          </button>
        </div>
      </div>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="org-success">
          {notice}
        </div>
      )}
      {busy && !data && <div className="skeleton">Loading leave…</div>}
      {data && (
        <>
          {policy ? (
            <div className="leave-metrics">
              {[
                ["Annual paid days", policy.allowance],
                ["Approved", policy.allowance - policy.remaining],
                ["Pending paid days", policy.pending],
                ["Available to request", policy.remaining - policy.pending],
              ].map(([label, n]) => (
                <div key={label} className="box">
                  <small>{label}</small>
                  <strong>{n}</strong>
                </div>
              ))}
            </div>
          ) : (
            <p>
              No policy for {year}.{" "}
              {data.can_configure && year >= thisYear
                ? "Set an allowance below."
                : "Contact an owner or admin."}
            </p>
          )}
          {data.rule && "error" in data.rule && (
            <p role="alert">
              {data.rule.error}{" "}
              {linked
                ? "New decisions are paused."
                : "Manual settings remain in effect."}
            </p>
          )}
          {rule && (
            <div className="leave-preview">
              <strong>
                {rule.title} / Version {rule.version}
              </strong>
              <p>{rule.excerpt}</p>
              <small>
                {rule.active
                  ? "Approved allowance"
                  : linked
                    ? "Awaiting renewed approval"
                    : "Proposed allowance only"}{" "}
                / {rule.allowance} paid days per employee
              </small>
              {policy?.locked && policy.allowance !== rule.allowance && (
                <p>
                  The new allowance must cover all pending and approved paid
                  requests.
                </p>
              )}
            </div>
          )}
          {data.can_configure && !data.rule && (
            <small>
              To propose a rule, publish a policy in HR Helpdesk titled Paid
              leave {year} with one sentence such as &quot;Employees receive 18
              paid leave days annually.&quot;
            </small>
          )}
          {data.can_configure &&
            year >= thisYear &&
            (!policy?.locked || canRebind) &&
            (!linked || rule) && (
              <details
                key={[year, policy?.revision, rule?.version].join("-")}
                className="box"
                open={!policy || (!!rule && !rule.active)}
              >
                <summary>Configure {year} policy</summary>
                <form className="rec-form" onSubmit={savePolicy}>
                  <label>
                    Paid days per employee
                    <input
                      type="number"
                      name="allowance"
                      min="0"
                      max="366"
                      required={!rule}
                      readOnly={linked || policy?.locked}
                      defaultValue={
                        linked ? rule?.allowance : policy?.allowance
                      }
                    />
                  </label>
                  <label>
                    Holidays (YYYY-MM-DD, comma separated)
                    <textarea
                      name="holidays"
                      readOnly={policy?.locked}
                      defaultValue={policy?.holidays.join(", ")}
                    />
                  </label>
                  <small>
                    {week}. Existing requests lock holidays and manual
                    changes.
                  </small>
                  {!linked && !policy?.locked && (
                    <button className="solid" disabled={busy}>
                      {rule ? "Save manual allowance" : "Save policy"}
                    </button>
                  )}
                  {rule && (
                    <button value="bind" className="solid" disabled={busy}>
                      Approve {rule.allowance} days from version {rule.version}
                    </button>
                  )}
                </form>
              </details>
            )}
          {policy && (
            <small>
              Working week · {week}. Holidays ·{" "}
              {policy.holidays.join(", ") || "None configured"}
            </small>
          )}
          {year >= thisYear && (
            <Panel title="Request leave">
              {plan ? (
                <div className="leave-preview">
                  <strong>{dates(plan)}</strong>
                  {plan.source && (
                    <p>
                      Source: {plan.source.title} / Version{" "}
                      {plan.source.version} / {plan.source.allowance} paid days
                      annually
                    </p>
                  )}
                  <div>
                    {details(plan)} · {activeOrg.name}
                  </div>
                  <p>
                    {plan.remaining -
                      plan.pending -
                      (plan.kind === "paid" ? plan.days : 0)}{" "}
                    paid days available after this request. A different owner,
                    admin or HR member must approve.
                  </p>
                  <div className="leave-bar">
                    <button
                      disabled={busy}
                      className="solid"
                      onClick={() => submit(plan)}
                    >
                      Submit for approval
                    </button>
                    <button disabled={busy} onClick={() => setPlan(null)}>
                      Edit request
                    </button>
                  </div>
                </div>
              ) : (
                <form className="rec-form" onSubmit={preview}>
                  <div className="leave-bar">
                    <button
                      type="button"
                      disabled={busy}
                      aria-pressed={!manual}
                      onClick={() => setManual(false)}
                    >
                      <Sparkles />
                      Veymant AI
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      aria-pressed={manual}
                      onClick={() => setManual(true)}
                    >
                      <CalendarDays />
                      Select dates
                    </button>
                  </div>
                  {manual ? (
                    <div className="rec-form-grid">
                      <label>
                        Type
                        <select name="kind">
                          <option value="paid">Paid</option>
                          <option value="unpaid">Unpaid</option>
                        </select>
                      </label>
                      <label>
                        From
                        <input
                          required
                          type="date"
                          name="start_date"
                          min={year === thisYear ? data.today : year + "-01-01"}
                          max={year + "-12-31"}
                        />
                      </label>
                      <label>
                        Through
                        <input
                          required
                          type="date"
                          name="end_date"
                          min={year === thisYear ? data.today : year + "-01-01"}
                          max={year + "-12-31"}
                        />
                      </label>
                    </div>
                  ) : (
                    <label>
                      When do you need time off?
                      <input
                        value={prompt}
                        disabled={busy}
                        onChange={(e) => setPrompt(e.target.value)}
                        required
                        maxLength={240}
                        placeholder="I need leave next Monday and Tuesday"
                      />
                    </label>
                  )}
                  <small>
                    Preview before submitting. Requests default to paid leave.
                    You can also say “unpaid leave tomorrow”.
                  </small>
                  <button className="solid" disabled={busy}>
                    Preview request
                  </button>
                </form>
              )}
            </Panel>
          )}
          {data.can_review && (
            <Panel title={"Awaiting your approval · " + data.queue.length}>
              {list(data.queue, true)}
            </Panel>
          )}
          <Panel title="My requests">{list(data.mine)}</Panel>
        </>
      )}
    </div>
  );
}
