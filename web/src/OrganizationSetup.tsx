import { useEffect, useState, FormEvent } from "react";
import { useSpace, errorText, Panel } from "./shared";

const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
type Settings = {
  revision: number;
  headquarters: string;
  offices: string[];
  countries: string[];
  timezone: string;
  currency: string;
  fiscal_start_month: number;
  working_days: number[];
  opens: string;
  closes: string;
};
const blank: Settings = {
  revision: 0,
  headquarters: "",
  offices: [],
  countries: [],
  timezone: "",
  currency: "",
  fiscal_start_month: 1,
  working_days: [],
  opens: "",
  closes: "",
};
const list = (v: string) =>
  v
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
export default function OrganizationSetup({ orgId }: { orgId: string }) {
  const { api, go } = useSpace();
  const path = "/organizations/" + orgId + "/setup";
  const [value, setValue] = useState<Settings | null>(null);
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let live = true;
    setError("");
    setValue(null);
    setNotice("");
    setStep(0);
    api(path)
      .then((data) => {
        if (live) setValue({ ...blank, ...data });
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [path, reload]);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!value || busy) return;
    const form = new FormData(e.currentTarget);
    const text = (key: string) => String(form.get(key) || "").trim();
    setError("");
    setNotice("");
    if (step === 1) {
      const next = {
        ...value,
        headquarters: text("headquarters"),
        countries: list(text("countries")),
        offices: list(text("offices")),
        currency: text("currency").toUpperCase(),
        timezone: text("timezone"),
        fiscal_start_month: Number(text("month")),
      };
      if (!next.countries.length || !next.headquarters) {
        setError("Enter headquarters and at least one country.");
        return;
      }
      try {
        new Intl.DateTimeFormat("en", { timeZone: next.timezone });
      } catch {
        setError("Use an IANA zone such as Asia/Kolkata.");
        return;
      }
      setValue(next);
      setStep(2);
      return;
    }
    if (step === 2) {
      const next = {
        ...value,
        working_days: form.getAll("day").map(Number),
        opens: text("opens"),
        closes: text("closes"),
      };
      if (!next.working_days.length || next.opens >= next.closes) {
        setError("Select working days and an end time after opening.");
        return;
      }
      setValue(next);
      setStep(3);
      return;
    }
    setBusy(true);
    try {
      const saved = await api(path, value);
      setValue(saved);
      setStep(0);
      setNotice("Operating settings saved.");
    } catch (e) {
      setError(errorText(e));
      if ([403, 404].includes((e as { status?: number }).status || 0))
        setValue(null);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel title="Organization setup">
      {error && (
        <div role="alert">
          {error}{" "}
          <button onClick={() => setReload((n) => n + 1)}>
            Reload saved settings
          </button>
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
      {!value && !error && <p className="skeleton">Loading settings...</p>}
      {value && (
        <>
          {(step === 3 || (!step && value.revision > 0)) && (
            <div>
              <h3>
                {step ? "3 of 3 / Review settings" : "Operating calendar"}
              </h3>
              <p>
                {value.headquarters} / {value.countries.join(", ")}
              </p>
              {!!value.offices.length && (
                <p>Offices: {value.offices.join(", ")}</p>
              )}
              <p>
                {value.currency} / Financial year begins in month{" "}
                {value.fiscal_start_month}
              </p>
              <p>
                {value.working_days.map((d) => days[d]).join(", ")} /{" "}
                {value.opens} - {value.closes} ({value.timezone})
              </p>
            </div>
          )}
          {!step ? (
            <div className="chips">
              <button
                className="solid"
                onClick={() => {
                  setNotice("");
                  setStep(1);
                }}
              >
                {value.revision ? "Edit setup" : "Start setup"}
              </button>
              <button onClick={() => go("Departments")}>
                Manage departments
              </button>
              <button onClick={() => go("Leave")}>Leave calendars</button>
            </div>
          ) : (
            <form className="rec-form" onSubmit={submit}>
              <fieldset
                hidden={step !== 1}
                disabled={step !== 1}
                className="rec-form-grid"
              >
                <legend>1 of 3 / Company locations and finance</legend>
                <label>
                  Headquarters
                  <input
                    required
                    name="headquarters"
                    maxLength={120}
                    defaultValue={value.headquarters}
                  />
                </label>
                <label>
                  Countries (comma separated)
                  <input
                    required
                    name="countries"
                    defaultValue={value.countries.join(", ")}
                  />
                </label>
                <label>
                  Offices (comma separated)
                  <input
                    name="offices"
                    defaultValue={value.offices.join(", ")}
                  />
                </label>
                <label>
                  Time zone
                  <input
                    name="timezone"
                    placeholder="Asia/Kolkata"
                    required
                    defaultValue={value.timezone}
                  />
                </label>
                <label>
                  Currency code
                  <input
                    name="currency"
                    pattern="[a-zA-Z]{3}"
                    required
                    placeholder="INR"
                    defaultValue={value.currency}
                  />
                </label>
                <label>
                  Financial year start month
                  <input
                    type="number"
                    min="1"
                    max="12"
                    required
                    name="month"
                    defaultValue={value.fiscal_start_month}
                  />
                </label>
              </fieldset>
              <fieldset hidden={step !== 2} disabled={step !== 2}>
                <legend>2 of 3 / Working days</legend>
                <div className="chips">
                  {days.map((d, i) => (
                    <label key={d}>
                      <input
                        type="checkbox"
                        name="day"
                        value={i}
                        defaultChecked={value.working_days.includes(i)}
                      />
                      {d}
                    </label>
                  ))}
                </div>
                <div className="rec-form-grid">
                  <label>
                    Opening time
                    <input
                      type="time"
                      required
                      name="opens"
                      defaultValue={value.opens}
                    />
                  </label>
                  <label>
                    Closing time
                    <input
                      type="time"
                      required
                      name="closes"
                      defaultValue={value.closes}
                    />
                  </label>
                </div>
              </fieldset>
              <small>
                New annual leave calendars inherit these days. Existing
                calendars stay unchanged. Business hours describe the office
                schedule.
              </small>
              <div className="chips">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    step === 1 ? setReload((n) => n + 1) : setStep(step - 1)
                  }
                >
                  {step === 1 ? "Cancel" : "Back"}
                </button>
                <button disabled={busy} className="solid">
                  {step === 3 ? "Save operating settings" : "Next step"}
                </button>
              </div>
            </form>
          )}
        </>
      )}
    </Panel>
  );
}
