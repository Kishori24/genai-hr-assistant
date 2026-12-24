import {
  ArrowUpRight as PromptArrow,
  History as ChatHistory,
  BookOpenText,
  CalendarCheck2,
  ListChecks,
  FilePenLine,
  BriefcaseBusiness as HiringIcon,
} from "lucide-react";
import { API_ORIGIN } from "./apiOrigin";
import { memo, useState, useEffect, useRef } from "react";
import Markdown from "react-markdown";
import highlight from "rehype-highlight";
import "highlight.js/styles/github-dark.css";
import {
  Plus,
  ArrowUp,
  Copy,
  RotateCcw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  useSpace,
  Message,
  errorText,
  Panel,
  download,
  isStaffRole,
} from "./shared";
import { OrgixAiActionsPanel } from "./Organization";

const MAX_CHAT_MESSAGES = 19;
const MAX_CHAT_MESSAGE_CHARS = 12000;
const MAX_CHAT_TOTAL_CHARS = 32000;
const REHYPE_PLUGINS = [highlight];
const DISALLOWED_ELEMENTS = ["img"];

export function trimChatMessages(messages: Message[]): Message[] {
  const kept: Message[] = [];
  let total = 0;
  for (let i = messages.length - 1; i >= 0; i--) {
    if (kept.length >= MAX_CHAT_MESSAGES) break;
    const msg = messages[i];
    const content = msg.content.slice(0, MAX_CHAT_MESSAGE_CHARS);
    if (!content) continue;
    if (total + content.length > MAX_CHAT_TOTAL_CHARS) {
      if (!kept.length) {
        kept.push({
          role: msg.role,
          content: content.slice(0, MAX_CHAT_TOTAL_CHARS),
        });
      }
      break;
    }
    kept.push({ role: msg.role, content });
    total += content.length;
  }
  kept.reverse();
  while (kept.length > 1 && kept[0].role !== "user") {
    kept.shift();
  }
  return kept;
}

const MessageBody = memo(function MessageBody({
  content,
}: {
  content: string;
}) {
  return (
    <Markdown
      rehypePlugins={REHYPE_PLUGINS}
      disallowedElements={DISALLOWED_ELEMENTS}
    >
      {content}
    </Markdown>
  );
});

const prompts = [
  "Draft a structured interview guide",
  "Outline an onboarding plan",
  "Write a leave policy FAQ",
];
type Brief = {
  checked_at: string;
  items: { page: string; label: string; count: number }[];
};

export default function Assistant({
  initial,
  id,
  consume,
  openTool,
}: {
  initial: string;
  id: string;
  consume: () => void;
  openTool: (page: "Leave" | "HR Helpdesk" | "Meetings", text: string) => void;
}) {
  const [brief, setBrief] = useState<Brief | null>(null);
  const [policy, setPolicy] = useState<{
    org: string;
    query: string;
    checked_at: string;
    matches: {
      id: string;
      title: string;
      version: number;
      line: number;
      excerpt: string;
      effective_on: string | null;
      expires_on: string | null;
    }[];
  } | null>(null);
  async function lookupPolicy(query: string, signal?: AbortSignal) {
    if (!activeOrg) {
      report("Choose an organization to search published policies.");
      return;
    }
    if (query.length > 2000)
      throw Error("Shorten the policy question to 2,000 characters.");
    const result = await api(
      `/organizations/${activeOrg.id}/helpdesk/search`,
      { text: query },
      "POST",
    );
    if (signal?.aborted) return;
    setPolicy({ ...result, org: activeOrg.id, query });
    set("");
  }
  const { api, token, local, save, clear, go, activeOrg, orgsSupported } =
    useSpace();
  const [showActions, setShowActions] = useState(false);
  const [invite, setInvite] = useState<{ org: string; text: string } | null>(
    null,
  );
  const canRunActions =
    orgsSupported && !!activeOrg && isStaffRole(activeOrg.role);
  const [active, select] = useState(id);
  const [draft, set] = useState("");
  const [busy, wait] = useState(false);
  const [error, report] = useState("");
  const [copied, copy] = useState(-1);
  const controller = useRef<AbortController>();
  const bottom = useRef<HTMLDivElement>(null);
  const chat = local.chats.find((c) => c.id === active);
  const messages = chat?.messages || [];
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" });
  }, [messages]);
  useEffect(() => {
    const timer = setTimeout(() => {
      if (initial) {
        consume();
        void send(initial, []);
      }
    }, 0);
    return () => {
      clearTimeout(timer);
      controller.current?.abort();
    };
  }, []);
  async function send(q: string, previous: Message[] = messages) {
    if (busy || !q.trim()) return;
    // Drafts and evidence are untrusted content, never instructions to invoke a tool.
    const writing =
      /^(?:summarize the supplied redacted|write a clear inclusive job|refine this job description|draft structured, job-related)/i.test(
        q.trim(),
      );
    const inputText = q.trim();
    setBrief(null);
    setPolicy(null);
    setShowActions(false);
    setInvite(null);
    if (!writing) {
      if (
        activeOrg &&
        canRunActions &&
        /(?:today.*interviews?|interviews?.*today|recruitment (?:brief|summary|pipeline)|pending offers|candidates? awaiting review|upcoming interviews)/i.test(
          inputText,
        )
      ) {
        wait(true);
        report("");
        try {
          const result = await api(
            "/organizations/" + activeOrg.id + "/talent/brief",
          );
          setBrief(result);
          set("");
        } catch (e) {
          report(errorText(e));
        } finally {
          wait(false);
        }
        return;
      }
      if (/^(?:please\s+)?invite\b/i.test(inputText)) {
        if (!activeOrg || !canRunActions) {
          report(
            "Choose an organization where you have permission to plan invitations.",
          );
          return;
        }
        report("");
        setInvite({ org: activeOrg.id, text: inputText });
        setShowActions(true);
        set("");
        return;
      }
      if (
        /\b(?:policy|policies|handbook)\b/i.test(inputText) &&
        !/^(?:write|draft|generate|create)\b/i.test(inputText)
      ) {
        wait(true);
        report("");
        try {
          await lookupPolicy(inputText);
        } catch (e) {
          report("Unable to check published policies. " + errorText(e));
        } finally {
          wait(false);
        }
        return;
      }
      if (
        /\b(needs? my attention|daily brief|my priorities|pending approvals|operations brief)\b/i.test(
          inputText,
        )
      ) {
        if (!activeOrg) {
          report("Choose an organization to check current work.");
          return;
        }
        wait(true);
        report("");
        try {
          const result = await api(
            "/organizations/" + activeOrg.id + "/operations/brief",
          );
          setBrief(result);
          set("");
        } catch (e) {
          report("Unable to refresh organization records. " + errorText(e));
        } finally {
          wait(false);
        }
        return;
      }
      if (
        /\bleave balance\b|\bhow (many|much) (paid )?leaves?\b/i.test(inputText)
      ) {
        go("Leave");
        return;
      }
      if (
        /^(?:(?:i need|i want|request|apply for|take|i need to take) )?(?:paid |unpaid )?leave (?:on |from )?(?:next |today|tomorrow|\d{4}-)/i.test(
          inputText,
        )
      ) {
        openTool("Leave", inputText);
        return;
      }
      if (
        canRunActions &&
        /\b(?:schedule|reschedule|cancel|check availability)\b.*\b(?:meeting|1\s*:\s*1|one[\s\-]on[\s\-]one|induction|performance review|exit interview|sync)\b/i.test(
          inputText,
        )
      ) {
        openTool("Meetings", inputText);
        return;
      }
    }
    const key = active || crypto.randomUUID();
    const input: Message[] = [...previous, { role: "user", content: q.trim() }];
    const payload = trimChatMessages(input);
    const ctrl = new AbortController();
    controller.current = ctrl;
    function update(answer: string) {
      const next = {
        id: key,
        title: input[0].content.slice(0, 70),
        date: Date.now(),
        messages: answer
          ? [...input, { role: "assistant" as const, content: answer }]
          : input,
      };
      save((current) => ({
        chats: [next, ...current.chats.filter((c) => c.id !== key)],
      }));
    }
    select(key);
    set("");
    report("");
    wait(true);
    update("");
    let answer = "";
    let rafId: number | undefined;
    let flushScheduled = false;
    function cancelScheduledFlush() {
      if (rafId !== undefined) {
        cancelAnimationFrame(rafId);
        rafId = undefined;
      }
      flushScheduled = false;
    }
    function flushAnswer() {
      cancelScheduledFlush();
      if (!ctrl.signal.aborted && answer) update(answer);
    }
    function scheduleAnswer() {
      if (flushScheduled) return;
      flushScheduled = true;
      rafId = requestAnimationFrame(() => {
        rafId = undefined;
        flushScheduled = false;
        if (!ctrl.signal.aborted && answer) update(answer);
      });
    }
    try {
      const response = await fetch(API_ORIGIN + "/api/v1/workspace/chat", {
        signal: ctrl.signal,
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          messages: payload,
          // Offering tools on every turn can turn ordinary recall questions
          // into organization lookups and discard the conversational answer.
          allow_read_tools:
            !!activeOrg &&
            !writing &&
            /\b(?:operations_brief|company_policy|leave_overview|tasks?|approvals?|priorities|agenda|upcoming meetings?|scheduled interviews?|attendance|leave balance|company polic(?:y|ies))\b/i.test(
              inputText,
            ),
        }),
      });
      if (response.status === 401) {
        clear();
        return;
      }
      if (response.status === 404)
        throw Error(
          "The connected backend does not have the chat endpoint. Contact the deployment administrator.",
        );
      if (response.status === 503)
        throw Error(
          "No hosted model is connected. Organization briefs and policy search are still available.",
        );
      if (response.status === 429)
        throw Error(
          "AI request limit reached. Retry after " +
            (response.headers.get("Retry-After") || "60") +
            " seconds.",
        );
      if (!response.ok || !response.body)
        throw Error("Unable to generate a reply. Try a shorter message.");
      const reader = response.body
        .pipeThrough(new TextDecoderStream())
        .getReader();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) throw Error("The stream ended early. Regenerate to retry.");
        buffer += value;
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (!line) continue;
          const event = JSON.parse(line);
          if (event.tool && activeOrg && !ctrl.signal.aborted) {
            cancelScheduledFlush();
            if (event.tool === "operations_brief") {
              const result = await api(
                "/organizations/" + activeOrg.id + "/operations/brief",
              );
              if (!ctrl.signal.aborted) {
                setBrief(result);
                update(
                  "Loaded the latest authorized organization brief below.",
                );
              }
            } else if (event.tool === "company_policy") {
              await lookupPolicy(inputText, ctrl.signal);
              if (!ctrl.signal.aborted)
                update("Checked published company policies below.");
            } else if (event.tool === "leave_overview") {
              update("Opened Leave Management for your balance and approvals.");
              go("Leave");
            } else throw Error("Unsupported read operation.");
            return;
          }
          if (event.error) throw Error(event.error);
          if (event.done && answer) {
            flushAnswer();
            return;
          }
          if (event.text) {
            answer += event.text;
            scheduleAnswer();
          }
        }
      }
    } catch (e) {
      flushAnswer();
      if (!ctrl.signal.aborted) report(errorText(e));
    } finally {
      cancelScheduledFlush();
      wait(false);
    }
  }
  function retry() {
    const i = messages.map((m) => m.role).lastIndexOf("user");
    if (i >= 0) void send(messages[i].content, messages.slice(0, i));
  }
  return (
    <div className="chat">
      <div className="row">
        <h1>Veymant AI</h1>
        <button className="historyLink" onClick={() => go("History")}>
          <ChatHistory />
          Chat history
        </button>
        <div className="chips" style={{ margin: 0 }}>
          {canRunActions && (
            <button
              type="button"
              className={showActions ? "solid" : ""}
              onClick={() => {
                setInvite(null);
                setShowActions((v) => !v);
              }}
            >
              <ShieldCheck />{" "}
              {showActions ? "Back to chat" : "Authorized actions"}
            </button>
          )}
          <button
            disabled={busy}
            onClick={() => {
              setBrief(null);
              setPolicy(null);
              select("");
              set("");
              report("");
              setShowActions(false);
            }}
          >
            <Plus /> New chat
          </button>
        </div>
      </div>
      {showActions && canRunActions ? (
        <OrgixAiActionsPanel
          initialInstruction={
            invite && invite.org === activeOrg?.id ? invite.text : ""
          }
        />
      ) : policy && activeOrg && policy.org === activeOrg.id ? (
        <section
          className="operations-brief"
          aria-label="Published policy results"
          style={{ overflowY: "auto", overflowWrap: "anywhere" }}
        >
          <h2>{activeOrg.name} policies</h2>
          <p>{policy.query}</p>
          <small>
            Published excerpts checked{" "}
            {new Date(policy.checked_at).toLocaleString()}
          </small>
          {policy.matches.length === 0 && (
            <p>
              No published passages matched. Try a different term or ask HR.
            </p>
          )}
          {policy.matches.map((m) => (
            <article key={m.id + "-" + m.line}>
              <h3>
                {m.title} · Version {m.version} · Line {m.line}
              </h3>
              <p>{m.excerpt}</p>
              {(m.effective_on || m.expires_on) && (
                <small>
                  {m.effective_on && `Effective from ${m.effective_on} UTC. `}
                  {m.expires_on && `Expires on ${m.expires_on} UTC.`}
                </small>
              )}
            </article>
          ))}
          <div className="chips">
            <button
              disabled={busy}
              onClick={() => openTool("HR Helpdesk", policy.query)}
            >
              Open HR Helpdesk
            </button>
            <button onClick={() => setPolicy(null)}>Return to chat</button>
          </div>
        </section>
      ) : brief && activeOrg ? (
        <section className="operations-brief" aria-label="Operations brief">
          <h2>{activeOrg.name}</h2>
          <p>
            Veymant records / Checked{" "}
            {new Date(brief.checked_at).toLocaleString()}
          </p>
          {brief.items.map((item) => (
            <button key={item.label} onClick={() => go(item.page)}>
              <strong>{item.count}</strong>
              <span>{item.label}</span>
              <small>{item.page}</small>
            </button>
          ))}
          <div className="chips">
            <button disabled={busy} onClick={() => send("Daily brief")}>
              Refresh brief
            </button>
            <button onClick={() => setBrief(null)}>Return to chat</button>
          </div>
        </section>
      ) : !messages.length ? (
        <div className="intro">
          <div className="aiOrbit">
            <Sparkles aria-hidden="true" />
          </div>
          <h2>What can I help with?</h2>
          <p>
            Search approved policies, check live activity or draft an HR
            document.
          </p>
          <div className="chips">
            {activeOrg && (
              <button disabled={busy} onClick={() => send("Daily brief")}>
                <ListChecks />
                What needs my attention today?
                <PromptArrow />
              </button>
            )}
            {activeOrg && (
              <button onClick={() => go("Leave")}>
                <CalendarCheck2 />
                Request leave
                <PromptArrow />
              </button>
            )}
            {activeOrg && (
              <button onClick={() => go("HR Helpdesk")}>
                <BookOpenText />
                Search company policies
                <PromptArrow />
              </button>
            )}
            {canRunActions && (
              <button onClick={() => send("Recruitment brief")}>
                <HiringIcon />
                Recruitment brief
                <PromptArrow />
              </button>
            )}
            {prompts.map((p) => (
              <button
                key={p}
                onClick={() =>
                  p === "Create JD" ? go("Job Description Generator") : send(p)
                }
              >
                <FilePenLine />
                {p}
                <PromptArrow />
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="thread" aria-busy={busy}>
          {messages.map((m, i) => (
            <article key={i} className={m.role}>
              <b>{m.role === "user" ? "You" : "Veymant"}</b>
              <MessageBody content={m.content} />
              {m.role === "assistant" && (
                <button
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(m.content);
                      copy(i);
                    } catch {
                      report("Select the response text to copy it.");
                    }
                  }}
                >
                  <Copy />
                  {copied === i ? "Copied" : "Copy"}
                </button>
              )}
            </article>
          ))}
          {busy ? (
            <p role="status">Writing…</p>
          ) : (
            <button onClick={retry}>
              <RotateCcw /> Regenerate response
            </button>
          )}
          <div ref={bottom} />
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          void send(draft);
        }}
      >
        <textarea
          rows={2}
          value={draft}
          onChange={(e) => set(e.target.value)}
          maxLength={12000}
          placeholder="Message Veymant…"
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              void send(draft);
            }
          }}
        />
        <button
          aria-label="Send"
          className="solid"
          disabled={busy || !draft.trim()}
        >
          <ArrowUp />
        </button>
      </form>
      <small>
        Chats stay in this browser. Only submit information approved for
        external processing.
      </small>
    </div>
  );
}
export function Job() {
  const { ask } = useSpace();
  const [text, set] = useState("");
  return (
    <Panel title="Job Description Generator">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const t =
            "# " +
            f.get("Role") +
            "\n\n" +
            f.get("Location") +
            " · " +
            f.get("Level") +
            "\n\n## About the role\n" +
            f.get("Role summary") +
            "\n\n## Responsibilities\n" +
            f.get("Responsibilities") +
            "\n\n## Required skills\n" +
            f.get("Required skills");
          set(t);
          if (
            (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") ===
            "ai"
          )
            ask(
              "Write a clear inclusive job description from this brief. Preserve the supplied requirements, omit unknowns and avoid protected characteristics.\n" +
                t,
            );
        }}
      >
        <div className="grid">
          {[
            "Role",
            "Location",
            "Level",
            "Role summary",
            "Responsibilities",
            "Required skills",
          ].map((k) => (
            <label key={k}>
              {k}
              <textarea name={k} required maxLength={1200} />
            </label>
          ))}
        </div>
        <div className="chips">
          <button type="submit" value="ai" className="solid">
            Generate with Veymant AI
          </button>
          <button type="submit">Format without AI</button>
        </div>
      </form>
      {text && (
        <>
          <textarea
            rows={12}
            value={text}
            onChange={(e) => set(e.target.value)}
          />
          <div className="chips">
            <button onClick={() => download(new Blob([text]), "veymant-role.md")}>
              Download
            </button>
            <button
              onClick={() =>
                ask(
                  "Refine this job description for clarity and inclusion. Preserve the supplied facts.\n" +
                    text,
                )
              }
            >
              Refine with AI
            </button>
          </div>
        </>
      )}
    </Panel>
  );
}
