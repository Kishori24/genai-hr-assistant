import React from "react";
import { createRoot } from "react-dom/client";
import App, { consumeInviteFragment, consumeResetFragment } from "./App";
import "./style.css";
import "./veymant.css";

import { API_ORIGIN } from "./apiOrigin";
const offer = location.hash.startsWith("#offer=") ? location.hash.slice(7) : "";
if (offer) history.replaceState(null, "", location.pathname);
import { ThemePicker } from "./Brand";
function ResponsePage() {
  const [terms, show] = React.useState<{
      terms: string;
      respond_by: string;
      starts_on: string;
      status: string;
    }>(),
    [message, report] = React.useState(""),
    [busy, wait] = React.useState(false);
  async function read(decision?: string) {
    if (
      decision &&
      !confirm("Confirm your decision to " + decision + " this offer?")
    )
      return;
    wait(true);
    try {
      const result = await fetch(API_ORIGIN + "/api/v1/offer-response", {
        method: "POST",
        cache: "no-store",
        credentials: "omit",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: offer, decision }),
      });
      if (!result.ok) {
        show(undefined);
        report(
          "This link is unavailable. Contact the hiring team for a new link.",
        );
        return;
      }
      show(await result.json());
      report("");
    } catch {
      report(
        "Connection interrupted. Check with the hiring team before retrying.",
      );
    } finally {
      wait(false);
    }
  }
  return (
    <main className="shell">
      <section className="panel">
        <ThemePicker/><h1>Veymant | Private offer</h1>
        {message && <p role="alert">{message}</p>}
        {!terms ? (
          <button className="primary" disabled={busy} onClick={() => read()}>
            View offer
          </button>
        ) : terms.status === "issued" ? (
          <>
            <p style={{ whiteSpace: "pre-wrap" }}>{terms.terms}</p>
            <p>
              Start date {terms.starts_on} ? Respond by {terms.respond_by}
            </p>
            <button
              className="primary"
              disabled={busy}
              onClick={() => read("accept")}
            >
              Accept
            </button>
            <button disabled={busy} onClick={() => read("decline")}>
              Decline
            </button>
          </>
        ) : (
          <p>Offer {terms.status}. Your response has been recorded.</p>
        )}
      </section>
    </main>
  );
}
const initialReset = consumeResetFragment();
const initialInvite = consumeInviteFragment();

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {offer ? (
      <ResponsePage />
    ) : (
      <App initialReset={initialReset} initialInvite={initialInvite} />
    )}
  </React.StrictMode>,
);
