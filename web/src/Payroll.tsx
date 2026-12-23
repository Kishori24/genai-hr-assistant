import { useCallback, useEffect, useRef, useState } from "react";
import { errorText, Panel, useSpace } from "./shared";

const inputs = {
  base: "Base pay",
  additions: "Other earnings",
  deductions: "Deductions",
};
const labels = {
  publish: "Publish statement",
  return: "Return for changes",
  dispute: "Report discrepancy",
};
type Action = keyof typeof labels;
type Amounts = Record<keyof typeof inputs | "gross" | "net", string>;
type Row = {
  id: string;
  employee_id: string;
  name: string;
  period: string;
  currency: string;
  status: string;
  revision: number;
  values: Amounts;
  actions: (Action | "revise")[];
  history: {
    revision: number;
    status: string;
    at: string;
    reason?: string;
    net?: string;
  }[];
};
type Data = {
  staff: boolean;
  currency: string | null;
  people: { id: string; name: string; email: string }[];
  items: Row[];
};
export default function Payroll() {
  const { activeOrg, api } = useSpace();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [month, setMonth] = useState("");
  const serial = useRef(0);
  const path = `/organizations/${activeOrg?.id}/payroll`;
  const load = useCallback(async () => {
    if (!activeOrg) return;
    const id = ++serial.current;
    try {
      const res = await api(path);
      if (id === serial.current) {
        setData(res);
        setError("");
      }
    } catch (e) {
      if (id === serial.current) {
        setData(null);
        setError(errorText(e));
      }
    }
  }, [api, path, activeOrg?.id]);
  useEffect(() => {
    void load();
    return () => {
      serial.current++;
    };
  }, [load]);
  async function write(
    url: string,
    body: Record<string, unknown>,
    form: HTMLFormElement,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api(url, body, "POST");
      form.reset();
      setNotice(
        result.status === "review"
          ? "Sent for independent review."
          : "Statement " + result.status + ".",
      );
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  if (!activeOrg)
    return (
      <Panel title="Payroll">
        Choose an organization to view your statements.
      </Panel>
    );
  function prepare(row?: Row) {
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void write(
            path,
            {
              ...Object.fromEntries(new FormData(e.currentTarget)),
              revision: row?.revision || 0,
              currency: row?.currency || data?.currency,
              ...(row
                ? { employee_id: row.employee_id, period: row.period }
                : {}),
            },
            e.currentTarget,
          );
        }}
      >
        {!row && (
          <div className="org-inline-form">
            <label>
              Statement recipient
              <select required name="employee_id">
                <option value="">Choose employee</option>
                {data?.people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} · {p.email}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Pay period
              <input type="month" name="period" required />
            </label>
          </div>
        )}
        <div className="org-inline-form" style={{ flexWrap: "wrap" }}>
          {(Object.keys(inputs) as (keyof typeof inputs)[]).map((k) => (
            <label key={k}>
              {inputs[k]} ({row?.currency || data?.currency})
              <input
                name={k}
                required
                inputMode="decimal"
                pattern="[0-9]+([.][0-9]{1,2})?"
                maxLength={14}
                defaultValue={row?.values[k] ?? (k === "base" ? "" : "0")}
              />
            </label>
          ))}
        </div>
        <button disabled={busy} className="solid">
          Send for review
        </button>
      </form>
    );
  }
  const rows = (data?.items || []).filter((i) => !month || i.period === month);
  return (
    <>
      <div className="row">
        <div>
          <h1>Payroll</h1>
          <p>{activeOrg.name} · Monthly statements</p>
        </div>
        <button disabled={busy} onClick={() => void load()}>
          Refresh payroll
        </button>
      </div>
      <p>
        Statements use earnings and deductions supplied by HR. Publishing shares
        the statement with the employee. It does not transfer funds or file
        taxes.
      </p>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {data?.staff && (
        <Panel title="Statement preparation">
          {data.currency ? (
            <details>
              <summary>New statement · {data.currency}</summary>
              <p>
                An owner or administrator other than the preparer or recipient
                must approve.
              </p>
              {prepare()}
            </details>
          ) : (
            <p>Complete organization setup to set payroll currency.</p>
          )}
        </Panel>
      )}
      {data && (
        <>
          <label>
            Filter by month
            <input
              type="month"
              value={month}
              onChange={(e) => setMonth(e.target.value)}
            />
          </label>
          {!rows.length && <p>No statements available for this selection.</p>}
          {rows.map((row) => (
            <Panel
              key={row.id + "-" + row.revision}
              title={row.name + " · " + row.period}
            >
              <strong>
                {row.status} · {row.currency}
              </strong>
              <div className="org-stats">
                {Object.entries({
                  ...inputs,
                  gross: "Gross pay",
                  net: "Net pay",
                }).map(([k, label]) => (
                  <div key={k} className="box">
                    <small>{label}</small>
                    <strong>{row.values[k as keyof Amounts]}</strong>
                  </div>
                ))}
              </div>
              <details>
                <summary>Statement history</summary>
                <ol>
                  {row.history.map((item) => (
                    <li key={item.revision}>
                      {new Date(item.at).toLocaleString()} · {item.status}{" "}
                      {item.net && " · Net " + item.net}
                      <p>{item.reason}</p>
                    </li>
                  ))}
                </ol>
              </details>
              {row.actions.includes("revise")
                ? prepare(row)
                : row.actions.length > 0 && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        const action = (
                          e.nativeEvent as SubmitEvent
                        ).submitter?.getAttribute("value");
                        if (!action || !row.actions.includes(action as Action))
                          return;
                        if (
                          action === "publish" &&
                          !window.confirm(
                            `Publish ${row.period} to ${row.name} with net pay ${row.currency} ${row.values.net}?`,
                          )
                        )
                          return;
                        void write(
                          path + "/" + row.id,
                          {
                            revision: row.revision,
                            action,
                            reason: new FormData(e.currentTarget).get("reason"),
                          },
                          e.currentTarget,
                        );
                      }}
                    >
                      <label>
                        Decision note
                        <textarea
                          required
                          name="reason"
                          minLength={3}
                          maxLength={600}
                        />
                      </label>
                      <small>
                        Publication and discrepancy notes are shared with the
                        employee and HR staff.
                      </small>
                      <div className="chips">
                        {row.actions.map((a) => (
                          <button key={a} value={a} disabled={busy}>
                            {labels[a as Action]}
                          </button>
                        ))}
                      </div>
                    </form>
                  )}
            </Panel>
          ))}
        </>
      )}
    </>
  );
}
