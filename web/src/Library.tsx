import { useState } from "react";
import { FileText, Download, Trash2, Upload } from "lucide-react";
import {
  useSpace,
  Panel,
  Empty,
  progress,
  errorText,
  download,
  date,
} from "./shared";
function UploadFile({ kind }: { kind: string }) {
  const { local, save } = useSpace();
  const [error, set] = useState("");
  return (
    <>
      <label className="upload">
        <Upload /> Upload {kind.toLowerCase()}
        <input
          type="file"
          accept=".txt,.pdf,.docx,.jpg,.png"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (!file) return;
            if (!file.size || file.size > 10485760) {
              set("Choose a nonempty file up to 10 MB.");
              return;
            }
            set("");
            save({
              docs: [
                { id: crypto.randomUUID(), file, kind, date: Date.now() },
                ...local.docs,
              ],
            });
          }}
        />
      </label>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
export function Documents() {
  const { local, save, profile } = useSpace();
  return (
    <>
      <div className="row">
        <h1>Documents</h1>
        <button
          onClick={() =>
            download(
              new Blob([
                JSON.stringify(
                  {
                    profile,
                    ...local.extra,
                    files: local.docs.map((d) => ({
                      name: d.file.name,
                      type: d.kind,
                      date: d.date,
                    })),
                  },
                  null,
                  2,
                ),
              ]),
              "orgix.json",
            )
          }
        >
          <Download /> Export details
        </button>
      </div>
      <p>
        Files stay in this browser on this device. Download copies before
        clearing site data.
      </p>
      {["Resume", "Certificate", "Offer letter"].map((k) => (
        <Panel key={k} title={k + "s"} action={<UploadFile kind={k} />}>
          {local.docs.some((d) => d.kind === k) ? (
            local.docs
              .filter((d) => d.kind === k)
              .map((d) => (
                <div className="line" key={d.id}>
                  <FileText />
                  <span>{d.file.name}</span>
                  <small>{date(d.date)}</small>
                  <button
                    aria-label="Download"
                    onClick={() => download(d.file, d.file.name)}
                  >
                    <Download />
                  </button>
                  <button
                    aria-label="Remove"
                    onClick={() => {
                      if (confirm("Remove this local file?"))
                        save({ docs: local.docs.filter((x) => x.id !== d.id) });
                    }}
                  >
                    <Trash2 />
                  </button>
                </div>
              ))
          ) : (
            <Empty>No {k.toLowerCase()} uploaded yet.</Empty>
          )}
        </Panel>
      ))}
    </>
  );
}
export function Profile() {
  const { user, profile, local, api, setProfile, save } = useSpace();
  const [msg, set] = useState(""),
    [busy, wait] = useState(false);
  const pct = progress(profile, local);
  return (
    <>
      <div className="row">
        <h1>Candidate profile</h1>
        <b>{pct}% complete</b>
      </div>
      <progress max={100} value={pct} />
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const data = Object.fromEntries(
            new FormData(e.currentTarget),
          ) as Record<string, string>;
          const { Projects, Achievements, Certificates, ...fields } = data;
          const skills = fields.skills
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean);
          if (skills.length > 50) {
            set("Enter up to 50 skills.");
            return;
          }
          const rawYears = fields.experience_years.trim();
          const experienceYears = Number(rawYears);
          if (
            rawYears === "" ||
            !Number.isInteger(experienceYears) ||
            experienceYears < 0 ||
            experienceYears > 100
          ) {
            set("Enter a whole number of years between 0 and 100.");
            return;
          }
          wait(true);
          set("");
          try {
            setProfile(
              await api(
                "/candidates/profile/me",
                {
                  ...fields,
                  experience_years: experienceYears,
                  skills,
                },
                "PUT",
              ),
            );
            save({ extra: { Projects, Achievements, Certificates } });
            set("Profile saved.");
          } catch (e) {
            set(errorText(e));
          } finally {
            wait(false);
          }
        }}
      >
        <Panel title="Personal information">
          <p>
            {user.full_name} · {user.email}
          </p>
          <div className="grid">
            <label>
              Phone
              <input
                name="phone_number"
                maxLength={20}
                defaultValue={profile.phone_number || ""}
              />
            </label>
            <label>
              Location
              <input
                name="location"
                maxLength={255}
                defaultValue={profile.location || ""}
              />
            </label>
          </div>
          <label>
            About you
            <textarea
              name="bio"
              maxLength={1000}
              defaultValue={profile.bio || ""}
            />
          </label>
        </Panel>
        <div className="grid">
          <Panel title="Education">
            <input
              name="education"
              aria-label="Education"
              maxLength={255}
              defaultValue={profile.education || ""}
            />
          </Panel>
          <Panel title="Experience">
            <label>
              Years
              <input
                name="experience_years"
                type="number"
                min={0}
                max={100}
                step={1}
                required
                defaultValue={profile.experience_years}
              />
            </label>
          </Panel>
          <Panel title="Skills">
            <textarea
              aria-label="Skills separated by commas"
              name="skills"
              defaultValue={profile.skills.join(", ")}
            />
            <small>Comma separated, up to 50 skills</small>
          </Panel>
          {["Projects", "Certificates", "Achievements"].map((k) => (
            <Panel title={k} key={k}>
              <textarea name={k} aria-label={k} defaultValue={local.extra[k]} />
              <small>Stored on this device</small>
            </Panel>
          ))}
        </div>
        <div className="row">
          <UploadFile kind="Resume" />
          <button className="solid" disabled={busy}>
            {busy ? "Saving…" : "Save changes"}
          </button>
        </div>
        <p role="status">{msg}</p>
      </form>
    </>
  );
}
export function Resume() {
  const { local, profile } = useSpace();
  const [skills, set] = useState(profile.skills.join(", ")),
    [text, edit] = useState(""),
    [result, show] = useState<string[] | null>(null);
  const resume = local.docs.find((d) => d.kind === "Resume");
  return (
    <>
      <h1>Resume Analyzer</h1>
      <p>
        Local keyword preview. This score measures exact keyword coverage, not
        an employer’s ATS rating.
      </p>
      <div className="grid">
        <Panel title="Resume" action={<UploadFile kind="Resume" />}>
          <p>{resume?.file.name || "Add a file or paste your resume below."}</p>
          {resume?.file.name.toLowerCase().endsWith(".txt") && (
            <button
              onClick={async () => {
                edit(await resume.file.text());
                show(null);
              }}
            >
              Read text file
            </button>
          )}
          <label>
            Resume text · paste for PDF or DOCX
            <textarea
              rows={8}
              value={text}
              onChange={(e) => {
                edit(e.target.value);
                show(null);
              }}
            />
          </label>
          <label>
            Target skills, comma separated
            <input
              value={skills}
              onChange={(e) => {
                set(e.target.value);
                show(null);
              }}
            />
          </label>
          <button
            className="solid"
            disabled={!text.trim() || !skills.replaceAll(",", "").trim()}
            onClick={() =>
              show(
                skills
                  .split(",")
                  .map((s) => s.trim())
                  .filter(
                    (s) => s && !text.toLowerCase().includes(s.toLowerCase()),
                  ),
              )
            }
          >
            Analyze
          </button>
        </Panel>
        <Panel title="ATS score preview">
          {result ? (
            <>
              <h1>
                {Math.round(
                  100 *
                    (1 -
                      result.length /
                        skills.split(",").filter((s) => s.trim()).length),
                )}
                %
              </h1>
              <h2>Missing skills</h2>
              <p>{result.join(", ") || "All target keywords found."}</p>
              <h2>Recommendations</h2>
              <p>
                {result.length
                  ? "Add examples of the missing skills you actually used."
                  : "Show the impact of each skill with a specific example."}
              </p>
              {!/[0-9]/.test(text) && (
                <p>Include a measurable result in your experience section.</p>
              )}
            </>
          ) : (
            <Empty>
              Enter your resume text and target skills to compare them.
            </Empty>
          )}
        </Panel>
      </div>
    </>
  );
}
