import { API_ORIGIN } from "./apiOrigin";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { Panel, errorText, useSpace } from "./shared";

type VaultDoc = {
  id: string;
  title: string;
  category: string;
  visibility: "hr_only" | "employee_self" | "all_employees";
  owner_employee_id: string | null;
  owner_name: string | null;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
  sha256_hash: string;
  created_at: string;
};
type VaultPayload = {
  staff: boolean;
  categories: string[];
  visibilities: string[];
  people: { id: string; name: string }[];
  items: VaultDoc[];
};

const CAT_LABELS: Record<string, string> = {
  contract: "Contract",
  offer_letter: "Offer letter",
  policy: "Policy",
  identity: "Identity record",
  payroll: "Payroll",
  performance: "Performance",
  onboarding: "Onboarding",
  other: "Other",
};

const VIS_LABELS: Record<string, string> = {
  hr_only: "HR only",
  employee_self: "Employee self",
  all_employees: "All employees",
};

function fmtBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export default function Vault() {
  const { activeOrg, token, api } = useSpace();
  const basePath = "/organizations/" + activeOrg?.id + "/documents";
  const apiRoot = API_ORIGIN + "/api/v1";

  const [data, setData] = useState<VaultPayload | null>(null);
  const [filterCat, setFilterCat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Upload form
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("policy");
  const [visibility, setVisibility] = useState("all_employees");
  const [ownerId, setOwnerId] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const load = useCallback(async () => {
    if (!activeOrg?.id) return;
    const qs = filterCat ? `?category=${encodeURIComponent(filterCat)}` : "";
    setData((await api(basePath + qs)) as VaultPayload);
  }, [activeOrg?.id, api, basePath, filterCat]);

  useEffect(() => {
    if (!activeOrg?.id) {
      setData(null);
      return;
    }
    let live = true;
    const qs = filterCat ? `?category=${encodeURIComponent(filterCat)}` : "";
    api(basePath + qs)
      .then((res) => {
        if (live) setData(res as VaultPayload);
      })
      .catch((e) => {
        if (live) setError(errorText(e));
      });
    return () => {
      live = false;
    };
  }, [activeOrg?.id, api, basePath, filterCat]);

  async function upload(e: FormEvent) {
    e.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const form = new FormData();
      form.append("title", title.trim());
      form.append("category", category);
      form.append("visibility", visibility);
      if (ownerId) form.append("owner_employee_id", ownerId);
      form.append("file", file);
      const res = await fetch(apiRoot + basePath, {
        method: "POST",
        headers: { Authorization: "Bearer " + token },
        body: form,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Upload failed (${res.status})`);
      }
      setTitle("");
      setFile(null);
      setOwnerId("");
      await load();
      setNotice("Document encrypted/verified with SHA-256 and saved to the vault.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function download(doc: VaultDoc) {
    setBusy(true);
    setError("");
    try {
      const res = await fetch(apiRoot + basePath + "/" + doc.id + "/download", {
        headers: { Authorization: "Bearer " + token },
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Download failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = doc.original_filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(doc: VaultDoc) {
    if (!confirm(`Delete "${doc.title}" permanently from the vault?`)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(basePath + "/" + doc.id, undefined, "DELETE");
      await load();
      setNotice("Document deleted.");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!activeOrg) {
    return (
      <Panel title="Document Vault">
        <p>Select or create an organization to access secure HR documents.</p>
      </Panel>
    );
  }

  return (
    <Panel
      title="HR Document Vault"
      action={
        <div className="leave-bar">
          <select aria-label="Filter by category" value={filterCat} onChange={(e) => setFilterCat(e.target.value)}>
            <option value="">All categories</option>
            {(data?.categories ?? Object.keys(CAT_LABELS)).map((c) => (
              <option key={c} value={c}>{CAT_LABELS[c] ?? c}</option>
            ))}
          </select>
          <button disabled={busy} onClick={() => void load()}>Refresh</button>
        </div>
      }
    >
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {data?.staff && (
        <form className="rec-form" style={{ marginBottom: 16 }} onSubmit={upload}>
          <div className="rec-form-grid">
            <label>
              Document title
              <input required minLength={2} maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g., 2027 Employee Handbook" />
            </label>
            <label>
              Category
              <select value={category} onChange={(e) => setCategory(e.target.value)}>
                {data.categories.map((c) => (
                  <option key={c} value={c}>{CAT_LABELS[c] ?? c}</option>
                ))}
              </select>
            </label>
            <label>
              Visibility
              <select value={visibility} onChange={(e) => setVisibility(e.target.value)}>
                {data.visibilities.map((v) => (
                  <option key={v} value={v}>{VIS_LABELS[v] ?? v}</option>
                ))}
              </select>
            </label>
            {visibility === "employee_self" && (
              <label>
                Employee owner
                <select required value={ownerId} onChange={(e) => setOwnerId(e.target.value)}>
                  <option value="">Select employee</option>
                  {data.people.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <label>
            File (PDF, DOCX, PNG, JPG, WEBP, TXT, CSV · max 10 MB)
            <input
              type="file"
              required
              accept=".pdf,.docx,.png,.jpg,.jpeg,.webp,.txt,.csv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <button className="solid" disabled={busy || !file}>Upload to vault</button>
        </form>
      )}

      {data && !data.items.length && <p>No vault documents visible for your role.</p>}
      {data?.items.map((doc) => (
        <article className="leave-entry" key={doc.id}>
          <div>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <b>{doc.title}</b>
              <span className="org-badge">{CAT_LABELS[doc.category] ?? doc.category}</span>
              <span className="org-badge">{VIS_LABELS[doc.visibility] ?? doc.visibility}</span>
            </div>
            <small>
              {doc.original_filename} · {fmtBytes(doc.size_bytes)}
              {doc.owner_name ? ` · Owner: ${doc.owner_name}` : ""}
              {" · SHA-256: "}{doc.sha256_hash.slice(0, 12)}…
            </small>
          </div>
          <div className="leave-bar">
            <button disabled={busy} onClick={() => void download(doc)}>Download</button>
            {data.staff && (
              <button disabled={busy} onClick={() => void remove(doc)}>Delete</button>
            )}
          </div>
        </article>
      ))}
    </Panel>
  );
}
