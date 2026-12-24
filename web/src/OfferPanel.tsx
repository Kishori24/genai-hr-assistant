import { useState } from "react";
import { useSpace, errorText } from "./shared";

type Offer = {
  terms: string;
  starts_on: string;
  respond_by: string;
  revision: number;
  status: string;
};
type Review = { onboarding?: string; offer: Offer | null; can_issue?: boolean };

export default function OfferPanel({
  applicationId,
  staff = false,
}: {
  applicationId: string;
  staff?: boolean;
}) {
  const { api, activeOrg, go } = useSpace();
  const [data, setData] = useState<Review | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, toggle] = useState(false);
  const [previewDraft, setPreviewDraft] = useState<{
    terms: string;
    respond_by: string;
    starts_on: string;
  } | null>(null);
  const [linkNotice, setLinkNotice] = useState("");
  const [linkFallback, setLinkFallback] = useState("");
  const admin = staff && ["owner", "admin"].includes(activeOrg?.role || "");
  const url =
    (staff
      ? "/organizations/" + activeOrg?.id + "/applications/"
      : "/applications/me/") +
    applicationId +
    "/offer";
  const row = data?.offer;
  async function run(action?: string, form?: FormData) {
    if (busy) return;
    if (
      action &&
      !window.confirm(
        action === "issue"
          ? "Approve and issue these terms? Share a private response link separately."
          : "Confirm action: " + action + "?",
      )
    )
      return;
    setBusy(true);
    setError("");
    let saved = false;
    try {
      if (action) {
        await api(url + (form ? "" : "/" + action), {
          ...(form ? Object.fromEntries(form.entries()) : {}),
          expected_revision: row?.revision ?? 0,
        });
        saved = true;
      }
      setData(await api(url));
      setLinkFallback("");
      setLinkNotice("");
      setPreviewDraft(null);
    } catch (e) {
      const status = (e as { status?: number }).status;
      if (saved || status === 403 || status === 404) setData(null);
      setError(
        (saved ? "Decision saved. Refresh to see it. " : "") + errorText(e),
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="offer-review">
      <button
        disabled={busy}
        aria-expanded={open}
        onClick={() => {
          toggle(!open);
          setData(null);
          setError("");
          setPreviewDraft(null);
          setLinkNotice("");
          setLinkFallback("");
          if (!open) void run();
        }}
      >
        {open
          ? "Close offer details"
          : staff
            ? "Review employment offer"
            : "Check offer"}
      </button>
      {open && (
        <>
          <button disabled={busy} onClick={() => void run()}>
            Refresh offer
          </button>
          {busy && <small role="status">Checking offer...</small>}
          {error && <p role="alert">{error}</p>}
          {linkNotice && <p role="status">{linkNotice}</p>}
          {linkFallback && (
            <label className="rec-span-full">
              Private response link (copy manually; expires in 24 hours)
              <input
                type="text"
                readOnly
                value={linkFallback}
                onFocus={(e) => e.currentTarget.select()}
              />
            </label>
          )}
          {data && !row && !staff && (
            <p>No offer available for this application.</p>
          )}
          {row && (
            <section>
              <strong>
                Offer / {row.status} / Version {row.revision}
              </strong>
              <p>
                Respond by {row.respond_by} (UTC) / Start {row.starts_on}
              </p>
              <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                {row.terms}
              </p>
              <div className="chips">
                {staff && row.status === "accepted" && (
                  <>
                    {data?.onboarding === "invite" ? (
                      <button onClick={() => go("Organization")}>
                        Invite candidate to join first
                      </button>
                    ) : data?.onboarding === "ready" ? (
                      <button
                        disabled={busy}
                        onClick={() => void run("onboard")}
                      >
                        Create onboarding checklist
                      </button>
                    ) : (
                      <button onClick={() => go("Onboarding")}>
                        Open onboarding / {data?.onboarding}
                      </button>
                    )}
                  </>
                )}
                {staff && row.status === "review" && (
                  <>
                    {data?.can_issue ? (
                      <button
                        disabled={busy}
                        className="solid"
                        onClick={() => void run("issue")}
                      >
                        Issue offer
                      </button>
                    ) : (
                      <small>
                        Awaiting independent administrator approval.
                      </small>
                    )}
                    {admin && (
                      <button
                        disabled={busy}
                        onClick={() => void run("return")}
                      >
                        Return for revision
                      </button>
                    )}
                  </>
                )}
                {admin && row.status === "issued" && (
                  <button
                    onClick={async () => {
                      if (
                        !confirm(
                          "Create a 24-hour private link? Anyone with this link can read and respond. Send it only to the verified candidate.",
                        )
                      )
                        return;
                      setError("");
                      setLinkNotice("");
                      setLinkFallback("");
                      try {
                        const result = await api(url + "/response-link", {
                          expected_revision: row.revision,
                        });
                        const shareUrl =
                          location.origin + "/#offer=" + result.token;
                        try {
                          await navigator.clipboard.writeText(shareUrl);
                          setLinkNotice(
                            "Private link copied. It expires after 24 hours or when the offer changes.",
                          );
                        } catch {
                          setLinkFallback(shareUrl);
                          setLinkNotice(
                            "Clipboard blocked. Copy the private response link below.",
                          );
                        }
                      } catch (err) {
                        setError(
                          "Unable to create the private response link. " +
                            errorText(err),
                        );
                      }
                    }}
                  >
                    Copy private response link
                  </button>
                )}
                {admin && ["issued", "expired"].includes(row.status) && (
                  <button disabled={busy} onClick={() => void run("withdraw")}>
                    Withdraw offer
                  </button>
                )}
                {!staff && row.status === "issued" && (
                  <>
                    <button
                      disabled={busy}
                      className="solid"
                      onClick={() => void run("accept")}
                    >
                      Accept offer
                    </button>
                    <button disabled={busy} onClick={() => void run("decline")}>
                      Decline offer
                    </button>
                  </>
                )}
              </div>
            </section>
          )}
          {staff &&
            data &&
            (!row || ["returned", "withdrawn"].includes(row.status)) && (
              <form
                onChange={() => setPreviewDraft(null)}
                className="rec-form"
                key={row?.revision ?? 0}
                onSubmit={(e) => {
                  e.preventDefault();
                  void run("submit for review", new FormData(e.currentTarget));
                }}
              >
                <small>
                  Complete a human interview before submitting. A different
                  administrator must review the terms before the candidate can
                  see them.
                </small>
                <label>
                  Employment terms
                  <textarea
                    name="terms"
                    required
                    minLength={20}
                    maxLength={12000}
                    rows={6}
                    defaultValue={row?.terms}
                  />
                </label>
                <div className="rec-form-grid">
                  <label>
                    Respond by (UTC)
                    <input
                      type="date"
                      name="respond_by"
                      required
                      defaultValue={row?.respond_by}
                    />
                  </label>
                  <label>
                    Start date
                    <input
                      type="date"
                      name="starts_on"
                      required
                      defaultValue={row?.starts_on}
                    />
                  </label>
                </div>
                <div className="chips">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={(e) => {
                      if (previewDraft) {
                        setPreviewDraft(null);
                        return;
                      }
                      const formEl = e.currentTarget.form;
                      if (!formEl?.reportValidity()) return;
                      const fd = new FormData(formEl);
                      setPreviewDraft({
                        terms: String(fd.get("terms") || ""),
                        respond_by: String(fd.get("respond_by") || ""),
                        starts_on: String(fd.get("starts_on") || ""),
                      });
                    }}
                  >
                    {previewDraft ? "Hide preview" : "Preview offer"}
                  </button>
                  <button disabled={busy} className="solid">
                    Submit offer for review
                  </button>
                </div>
                {previewDraft && (
                  <section
                    aria-label="Offer draft preview"
                    className="org-plan-card"
                  >
                    <strong>Offer preview (draft — not submitted yet)</strong>
                    <p>
                      Respond by {previewDraft.respond_by || "not set"} (UTC) ·
                      Start {previewDraft.starts_on || "not set"}
                    </p>
                    <p
                      style={{
                        whiteSpace: "pre-wrap",
                        overflowWrap: "anywhere",
                      }}
                    >
                      {previewDraft.terms ||
                        "Enter employment terms to preview."}
                    </p>
                  </section>
                )}
              </form>
            )}
        </>
      )}
    </div>
  );
}
