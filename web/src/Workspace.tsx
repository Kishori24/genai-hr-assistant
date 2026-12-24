import { ThemePicker, useTheme, Loading } from "./Brand";
import {
  Fragment,
  useState,
  useEffect,
  useRef,
  useCallback,
  lazy,
  Suspense,
} from "react";
import { del, get, set } from "idb-keyval";
import { motion, MotionConfig } from "framer-motion";
import {
  House,
  CalendarDays,
  Clock3,
  CalendarClock,
  ShieldAlert,
  ShieldCheck,
  MessagesSquare,
  Building2,
  Users,
  Sparkles,
  Files,
  UserRound,
  FileSearch,
  Mic,
  BriefcaseBusiness,
  ClipboardList,
  FileCheck2,
  ChartColumn,
  History,
  Settings2,
  LogOut,
  Bell,
  Megaphone,
  Network,
  Menu,
  Search,
  ChevronDown,
} from "lucide-react";
import {
  Local,
  Context,
  WorkspaceState,
  Organization,
  ORG_TAGLINE,
  errorText,
  progress,
} from "./shared";
import { Recent } from "./Home";
import { Documents } from "./Library";
import { Analytics, Settings } from "./Preferences";
import { EmployeesPage, OrganizationPage } from "./Organization";
import { isStaffRole } from "./shared";
const Talent = lazy(() => import("./Talent"));
const RecruitmentPage = lazy(() =>
  import("./Recruitment").then((m) => ({ default: m.RecruitmentPage })),
);

import Leave from "./Leave";
import Attendance from "./Attendance";
const Meetings = lazy(() => import("./Meetings"));
import Grievances from "./Grievances";
import Vault from "./Vault";
import Onboarding from "./Onboarding";
import Announcements from "./Announcements";
import Departments from "./Departments";
const Governance = lazy(() => import("./Governance"));
import Helpdesk from "./Helpdesk";
import "./workspace.css";
import "./enterprise.css";
import "./studio.css";
import "./workbench.css";
import {
  PanelLeftClose,
  PanelLeftOpen,
  ChevronRight as PathArrow,
} from "lucide-react";
const Assistant = lazy(() => import("./Assistant"));
const Assignments = lazy(() => import("./Assignments"));
const Payroll = lazy(() => import("./Payroll"));
const Job = lazy(() => import("./Assistant").then((m) => ({ default: m.Job })));
const pages = {
  Dashboard: House,
  Organization: Building2,
  Departments: Network,
  Announcements: Megaphone,
  Employees: Users,
  Leave: CalendarDays,
  Attendance: Clock3,
  Meetings: CalendarClock,
  Grievances: ShieldAlert,
  "HR Vault": Files,
  Onboarding: FileCheck2,
  Assignments: ClipboardList,
  Payroll: BriefcaseBusiness,
  Governance: ShieldCheck,
  "HR Helpdesk": MessagesSquare,
  Recruitment: ClipboardList,
  Candidates: Users,
  Assessments: FileCheck2,
  Offers: BriefcaseBusiness,
  "AI Assistant": Sparkles,
  "Resume Analyzer": FileSearch,
  Interviews: Mic,
  "Job Description Generator": BriefcaseBusiness,
  Documents: Files,
  Analytics: ChartColumn,
  History,
  Profile: UserRound,
  Settings: Settings2,
};
const talentPages = [
  "Recruitment",
  "Candidates",
  "Resume Analyzer",
  "Interviews",
  "Assessments",
  "Offers",
  "Job Description Generator",
];
const labels: Record<string, string> = {
  Dashboard: "HR Dashboard",
  "AI Assistant": "Veymant AI",
  Announcements: "Notifications",
  Recruitment: "Job Requisitions",
  Employees: "Employee Directory",
  Meetings: "HR Meetings",
  Leave: "Leave Management",
  Profile: "My HR Profile",
  Interviews: "Interview Management",
  Assessments: "Candidate Assessments",
  Offers: "Offer Management",
  "Resume Analyzer": "Resume Analysis",
  History: "Chat history",
  Assignments: "Performance & tasks",
  "HR Helpdesk": "Company Policies & Helpdesk",
};
const sections: [string, (keyof typeof pages)[]][] = [
  ["Workspace", ["Dashboard", "AI Assistant", "Announcements", "Analytics"]],
  [
    "Talent acquisition",
    [
      "Recruitment",
      "Job Description Generator",
      "Candidates",
      "Resume Analyzer",
      "Interviews",
      "Assessments",
      "Offers",
    ],
  ],
  [
    "Workforce",
    [
      "Employees",
      "Onboarding",
      "Departments",
      "Attendance",
      "Leave",
      "Payroll",
      "Assignments",
      "Meetings",
      "Grievances",
    ],
  ],
  [
    "Organization",
    ["Organization", "HR Helpdesk", "HR Vault", "Governance", "Documents"],
  ],
  ["Account", ["Profile", "History", "Settings"]],
];
const navItems = [
  ["Dashboard", "Home"],
  ["Organization", "Org"],
  ["AI Assistant", "AI"],
  ["Employees", "Team"],
  ["Profile", "Profile"],
] as const;
const defaults: Local = {
  chats: [],
  docs: [],
  extra: {},
  dark: false,
  alerts: true,
  seen: 0,
};
type Props = Pick<
  WorkspaceState,
  | "token"
  | "profile"
  | "user"
  | "setProfile"
  | "clear"
  | "logout"
  | "api"
  | "pendingInviteToken"
  | "clearPendingInvite"
> & {
  initialPage?: string;
  clearInitialPage?: () => void;
};
export default function Workspace(props: Props) {
  const {
    user,
    profile,
    logout,
    api,
    pendingInviteToken,
    clearPendingInvite,
    initialPage,
    clearInitialPage,
  } = props;
  const storageKey = "orgix:" + profile.user_id;
  const docsKey = storageKey + ":docs";
  const orgPrefKey = "orgix_org:" + profile.user_id;
  const [page, navigate] = useState(
      pendingInviteToken
        ? "Organization"
        : initialPage && initialPage in pages
          ? initialPage
          : "Dashboard",
    ),
    [menu, toggle] = useState(""),
    [query, search] = useState("");
  const [orgs, setOrgs] = useState<Organization[]>([]);
  const [toolDraft, setToolDraft] = useState({ org: "", text: "" });
  const [activeOrgId, setActiveOrgId] = useState<string>(() => {
    try {
      return localStorage.getItem(orgPrefKey) || "";
    } catch {
      return "";
    }
  });
  const [orgsSupported, setOrgsSupported] = useState(true);
  const [orgsLoading, setOrgsLoading] = useState(true);
  const [orgsError, setOrgsError] = useState("");
  const [storedLocal, update] = useState<Local>(defaults),
    [ready, loaded] = useState(false),
    [problem, warn] = useState("");
  const [chat, start] = useState({
    org: "" as string | undefined,
    id: "",
    initial: "",
    key: 0,
  });
  const mountedRef = useRef(true);
  const readyRef = useRef(false);
  const loadFailedRef = useRef(false);
  const deletedRef = useRef(false);
  const legacyDocsRef = useRef(false);
  const latestRef = useRef<Local>(defaults);
  const metaVerRef = useRef(0);
  const savedMetaVerRef = useRef(0);
  const docsVerRef = useRef(0);
  const savedDocsVerRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout>>();
  const inFlightRef = useRef<Promise<void> | null>(null);
  function flush(): Promise<void> {
    if (timerRef.current !== undefined) {
      clearTimeout(timerRef.current);
      timerRef.current = undefined;
    }
    const run = async () => {
      if (!readyRef.current || loadFailedRef.current || deletedRef.current)
        return;
      const snap = latestRef.current;
      const targetMetaVer = metaVerRef.current;
      const targetDocsVer = docsVerRef.current;
      const needDocs =
        targetDocsVer > savedDocsVerRef.current ||
        (legacyDocsRef.current && targetMetaVer > savedMetaVerRef.current);
      const needMeta = targetMetaVer > savedMetaVerRef.current;
      if (!needDocs && !needMeta) return;
      let failed = false;
      if (needDocs) {
        try {
          await set(docsKey, snap.docs);
          savedDocsVerRef.current = Math.max(
            savedDocsVerRef.current,
            targetDocsVer,
          );
          legacyDocsRef.current = false;
        } catch {
          failed = true;
        }
      }
      if (needMeta && !legacyDocsRef.current) {
        try {
          const { docs: _docs, ...meta } = snap;
          await set(storageKey, meta);
          savedMetaVerRef.current = Math.max(
            savedMetaVerRef.current,
            targetMetaVer,
          );
        } catch {
          failed = true;
        }
      }
      if (mountedRef.current) {
        warn(
          failed ? "Unable to save local changes. Check browser storage." : "",
        );
      }
    };
    const prev = inFlightRef.current;
    const next = prev ? prev.then(run, run) : run();
    const tracked = next.finally(() => {
      if (inFlightRef.current === tracked) inFlightRef.current = null;
    });
    inFlightRef.current = tracked;
    return tracked;
  }
  function scheduleFlush() {
    if (!readyRef.current || loadFailedRef.current || deletedRef.current)
      return;
    if (timerRef.current !== undefined) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      timerRef.current = undefined;
      void flush();
    }, 400);
  }
  const activeOrgIdRef = useRef(activeOrgId);
  activeOrgIdRef.current = activeOrgId;
  const orgRefreshSeqRef = useRef(0);
  const selectOrg = useCallback(
    (orgId: string) => {
      activeOrgIdRef.current = orgId;
      setActiveOrgId(orgId);
      try {
        if (orgId) localStorage.setItem(orgPrefKey, orgId);
        else localStorage.removeItem(orgPrefKey);
      } catch {
        // Ignore storage errors.
      }
    },
    [orgPrefKey],
  );
  const refreshOrgs = useCallback(
    async (preferOrgId?: string) => {
      const seq = ++orgRefreshSeqRef.current;
      setOrgsLoading(true);
      setOrgsError("");
      try {
        const list = (await api("/organizations")) as Organization[];
        if (!mountedRef.current || seq !== orgRefreshSeqRef.current) return;
        const safeList = Array.isArray(list) ? list : [];
        setOrgsSupported(true);
        setOrgs(safeList);
        const preferred = preferOrgId ?? activeOrgIdRef.current;
        if (safeList.length === 0) {
          selectOrg("");
        } else if (preferred && safeList.some((o) => o.id === preferred)) {
          selectOrg(preferred);
        } else {
          selectOrg(safeList[0].id);
        }
      } catch (e) {
        if (!mountedRef.current || seq !== orgRefreshSeqRef.current) return;
        const status =
          e && typeof e === "object" && "status" in e
            ? Number((e as { status: unknown }).status)
            : 0;
        if (status === 404 || status === 405) {
          setOrgsSupported(false);
          setOrgs([]);
          selectOrg("");
        } else {
          setOrgsError(errorText(e));
        }
      } finally {
        if (mountedRef.current && seq === orgRefreshSeqRef.current) {
          setOrgsLoading(false);
        }
      }
    },
    [api, selectOrg],
  );
  useEffect(() => {
    void refreshOrgs();
    // Load once per mounted user session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile.user_id]);
  useEffect(() => {
    if (pendingInviteToken) {
      navigate("Organization");
    }
  }, [pendingInviteToken]);
  useEffect(() => {
    if (initialPage && initialPage in pages) {
      navigate(initialPage);
      clearInitialPage?.();
    }
  }, [initialPage, clearInitialPage]);
  const activeOrg = orgs.find((o) => o.id === activeOrgId) || orgs[0] || null;
  const [activity, setActivity] = useState<{
    org: string;
    inbox: { page: string; text: string }[];
    recent: { page: string; text: string; at: string }[];
  } | null>(null);
  const [activityUnavailable, setActivityUnavailable] = useState(false);
  const [activityVisit, setActivityVisit] = useState(0);
  const orgId = activeOrg?.id;
  // Legacy records have no tenant. Keep them in personal mode only.
  const belongsHere = (chat: Local["chats"][number]) =>
    chat.organizationId === orgId;
  const local = {
    ...storedLocal,
    chats: storedLocal.chats.filter(belongsHere),
  };
  const feed = activity?.org === orgId ? activity : null;
  useEffect(() => {
    setActivity(null);
    setActivityUnavailable(false);
    if (!orgId || !local.alerts) return;
    let sequence = 0;
    async function refresh() {
      const request = ++sequence;
      try {
        const result = await api("/organizations/" + orgId + "/activity");
        if (sequence === request) {
          setActivity({ ...result, org: orgId });
          setActivityUnavailable(false);
        }
      } catch {
        if (sequence === request) {
          setActivity(null);
          setActivityUnavailable(true);
        }
      }
    }
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      sequence++;
      window.removeEventListener("focus", refresh);
    };
  }, [orgId, local.alerts, menu === "bell", api]);
  async function removeLocal() {
    deletedRef.current = true;
    if (timerRef.current !== undefined) {
      clearTimeout(timerRef.current);
      timerRef.current = undefined;
    }
    if (inFlightRef.current) await inFlightRef.current;
    try {
      localStorage.removeItem(orgPrefKey);
    } catch {
      // Ignore storage errors.
    }
    await Promise.all([del(storageKey), del(docsKey)]);
  }
  async function handleLogout() {
    await flush();
    logout();
  }
  useEffect(() => {
    let alive = true;
    mountedRef.current = true;
    Promise.all([get(storageKey), get(docsKey)])
      .then(([metaData, docsData]) => {
        if (!alive) return;
        const rawMeta =
          metaData && typeof metaData === "object"
            ? (metaData as Partial<Local>)
            : {};
        const hasLegacyDocs =
          Array.isArray(rawMeta.docs) && docsData === undefined;
        const loadedDocs = Array.isArray(docsData)
          ? docsData
          : hasLegacyDocs
            ? rawMeta.docs!
            : [];
        const next: Local = { ...defaults, ...rawMeta, docs: loadedDocs };
        latestRef.current = next;
        legacyDocsRef.current = hasLegacyDocs;
        readyRef.current = true;
        update(next);
        loaded(true);
      })
      .catch(() => {
        if (!alive) return;
        loadFailedRef.current = true;
        readyRef.current = true;
        warn(
          "Device storage unavailable. Changes will only last for this session.",
        );
        loaded(true);
      });
    return () => {
      alive = false;
    };
  }, [storageKey, docsKey]);
  useEffect(() => {
    const onPageHide = () => {
      void flush();
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") void flush();
    };
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      mountedRef.current = false;
      window.removeEventListener("pagehide", onPageHide);
      document.removeEventListener("visibilitychange", onVisibility);
      void flush();
    };
  }, []);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Escape") toggle("");
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        document.getElementById("finder")?.focus();
      }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, []);
  function save(p: Partial<Local> | ((current: Local) => Partial<Local>)) {
    if (deletedRef.current) return;
    const current = latestRef.current;
    const patch =
      typeof p === "function"
        ? p({ ...current, chats: current.chats.filter(belongsHere) })
        : p;
    const scoped = patch.chats
      ? {
          ...patch,
          chats: [
            ...patch.chats.map((c) => ({ ...c, organizationId: orgId })),
            ...current.chats.filter((c) => !belongsHere(c)),
          ],
        }
      : patch;
    const next: Local = { ...current, ...scoped };
    latestRef.current = next;
    if (next.docs !== current.docs) docsVerRef.current++;
    if (
      next.chats !== current.chats ||
      next.extra !== current.extra ||
      next.dark !== current.dark ||
      next.alerts !== current.alerts ||
      next.seen !== current.seen
    ) {
      metaVerRef.current++;
    }
    update(next);
    scheduleFlush();
  }
  function go(p: string) {
    setToolDraft({ org: "", text: "" });
    navigate(p);
    toggle("");
    search("");
    window.scrollTo(0, 0);
  }
  function ask(initial: string, id = "") {
    start({ org: orgId, initial, id, key: chat.key + 1 });
    go("AI Assistant");
  }
  const alerts = [
    ...local.docs.map((d) => d.file.name + " saved"),
    ...local.chats.map((c) => c.title),
  ].slice(0, 3);
  const allowed = (n: string) =>
    n in pages &&
    (!talentPages.includes(n) || isStaffRole(activeOrg?.role)) &&
    (n !== "Governance" ||
      ["admin", "owner"].includes(activeOrg?.role || "")) &&
    (!!activeOrg || ["Organization", "Settings"].includes(n));
  const visiblePage = allowed(page)
    ? page
    : activeOrg
      ? "Dashboard"
      : "Organization";
  const matches = [
    ...Object.keys(pages)
      .filter(allowed)
      .map((name) => ({ name: labels[name] || name, open: () => go(name) })),
    ...local.chats.map((c) => ({ name: c.title, open: () => ask("", c.id) })),
    ...local.docs.map((d) => ({
      name: d.file.name,
      open: () => go("Documents"),
    })),
  ]
    .filter((x) => x.name.toLowerCase().includes(query.toLowerCase()))
    .slice(0, 10);
  const orgKey = activeOrg?.id || "none";
  const screens: Record<string, React.ReactNode> = {
    Dashboard: <Talent key={orgKey} view="Dashboard" recent={feed?.recent} />,
    Organization: <OrganizationPage />,
    Employees: <EmployeesPage key={orgKey} />,
    Attendance: <Attendance key={orgKey + activityVisit} />,
    Meetings: (
      <Meetings
        key={orgKey + activityVisit}
        initial={toolDraft.org === orgKey ? toolDraft.text : ""}
      />
    ),
    Grievances: <Grievances key={orgKey + activityVisit} />,
    "HR Vault": <Vault key={orgKey} />,
    Onboarding: <Onboarding key={orgKey} />,
    Assignments: <Assignments key={orgKey} />,
    Payroll: <Payroll key={orgKey} />,
    Announcements: <Announcements key={orgKey + activityVisit} />,
    Departments: <Departments key={orgKey} />,
    Governance: <Governance key={orgKey} />,
    "HR Helpdesk": (
      <Helpdesk
        key={orgKey + activityVisit}
        initial={toolDraft.org === orgKey ? toolDraft.text : ""}
      />
    ),
    Leave: (
      <Leave
        key={orgKey + activityVisit}
        initial={toolDraft.org === orgKey ? toolDraft.text : ""}
      />
    ),
    Recruitment: <RecruitmentPage key={orgKey} />,

    "AI Assistant": (
      <Assistant key={orgKey + ":" + chat.key} {...chatProps()} />
    ),
    ...Object.fromEntries(
      ["Candidates", "Resume Analyzer", "Assessments", "Profile"].map(
        (name) => [name, <Talent key={orgKey + name} view={name} />],
      ),
    ),
    Interviews: <RecruitmentPage key={orgKey + "i"} applications />,
    Offers: <RecruitmentPage key={orgKey + "o"} offers applications />,
    "Job Description Generator": <Job />,
    Documents: <Documents />,
    Analytics: <Analytics key={orgKey} />,
    History: <Recent all />,

    Settings: <Settings />,
  };
  function chatProps() {
    return {
      id: chat.org === orgId ? chat.id : "",
      initial: chat.org === orgId ? chat.initial : "",
      consume: () => start((c) => ({ ...c, initial: "" })),
      openTool: (page: "Leave" | "HR Helpdesk" | "Meetings", text: string) => {
        go(page);
        setToolDraft({ org: orgKey, text });
      },
    };
  }
  const theme = useTheme();
  const [wide, setWide] = useState(false);
  const sectionTitle = sections.find(([, names]) =>
    names.some((n) => n === page),
  )?.[0];
  const initials = user.full_name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((n) => n[0])
    .join("")
    .toUpperCase();

  if (!ready) return <Loading />;
  return (
    <Context.Provider
      value={{
        ...props,
        logout: handleLogout,
        removeLocal,
        storageKey,
        local,
        save,
        go,
        ask,
        orgs,
        activeOrg,
        orgsSupported,
        orgsLoading,
        orgsError,
        selectOrg,
        refreshOrgs,
        pendingInviteToken,
        clearPendingInvite,
      }}
    >
      <MotionConfig reducedMotion="user">
        <div
          className={
            "space " + (theme === "dark" ? "night" : "") + (wide ? " wide" : "")
          }
        >
          {menu && (
            <button
              className="scrim"
              aria-label="Close menu"
              onClick={() => toggle("")}
            />
          )}
          <header>
            <button
              className="hamburger"
              aria-label="Navigation"
              onClick={() => toggle("drawer")}
            >
              <Menu />
            </button>
            <button className="logo" onClick={() => go("Dashboard")}>
              <img src="/favicon.svg" alt="" />
              Veymant
            </button>
            <button
              className="railToggle"
              aria-label={wide ? "Show sidebar" : "Hide sidebar"}
              aria-expanded={!wide}
              onClick={() => setWide(!wide)}
            >
              {wide ? <PanelLeftOpen /> : <PanelLeftClose />}
            </button>
            <div className="locationPath">
              {sectionTitle && (
                <>
                  <span>{sectionTitle}</span>
                  <PathArrow aria-hidden="true" />
                </>
              )}
              <strong>{labels[page] || page}</strong>
            </div>
            <div className="find">
              <Search />
              <input
                id="finder"
                aria-label="Search workspace"
                placeholder="Search"
                value={query}
                onFocus={() => toggle("search")}
                onChange={(e) => {
                  search(e.target.value);
                  toggle("search");
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") matches[0]?.open();
                }}
              />
              <kbd>Ctrl K</kbd>
              {menu === "search" && (
                <section className="pop">
                  {matches.map((m, i) => (
                    <button key={i} onClick={m.open}>
                      {m.name}
                    </button>
                  ))}
                  {!matches.length && "No matches"}
                </section>
              )}
            </div>
            <ThemePicker />
            <button
              aria-label="Notifications"
              onClick={() => {
                toggle(menu === "bell" ? "" : "bell");
                save({ seen: Date.now() });
              }}
            >
              <Bell />
              {local.alerts &&
                (!!feed?.inbox.length ||
                  Math.max(
                    local.chats[0]?.date || 0,
                    local.docs[0]?.date || 0,
                    Date.parse(feed?.recent[0]?.at || "") || 0,
                  ) > local.seen) && <i />}
            </button>
            <button
              aria-label="User menu"
              onClick={() => toggle(menu === "user" ? "" : "user")}
            >
              <b className="avatar">{initials}</b>
              <span className="userCaption">
                {user.full_name}
                <small>{activeOrg?.role}</small>
              </span>
              <ChevronDown />
            </button>
            {menu === "bell" && (
              <section
                className="pop"
                style={{ maxHeight: "65vh", overflowY: "auto" }}
              >
                {local.alerts && activityUnavailable && (
                  <p>Organization updates unavailable.</p>
                )}
                {local.alerts &&
                  feed &&
                  [...feed.inbox, ...feed.recent].map((item, i) => (
                    <button
                      key={i}
                      onClick={() => {
                        setActivityVisit((n) => n + 1);
                        go(item.page);
                      }}
                    >
                      {item.text}
                      {"at" in item && (
                        <small>
                          {new Date(String(item.at)).toLocaleDateString()}
                        </small>
                      )}
                    </button>
                  ))}
                {!local.alerts
                  ? "Notifications disabled"
                  : alerts.length
                    ? alerts.map((a, i) => <p key={i}>{a}</p>)
                    : feed?.inbox.length || feed?.recent.length
                      ? null
                      : "No recent activity"}
              </section>
            )}
            {menu === "user" && (
              <section className="pop">
                {user.email}
                {["Profile", "Settings"].map((n) => (
                  <button key={n} onClick={() => go(n)}>
                    {labels[n] || n}
                  </button>
                ))}
                <button onClick={handleLogout}>Log out</button>
              </section>
            )}
          </header>
          <aside className={menu === "drawer" ? "show" : ""}>
            {orgsSupported && (
              <div className="org-switcher">
                <label htmlFor="org-switcher-select">Active organization</label>
                {orgs.length > 0 ? (
                  <>
                    <select
                      id="org-switcher-select"
                      aria-label="Active organization"
                      value={activeOrg?.id || ""}
                      onChange={(e) => selectOrg(e.target.value)}
                    >
                      {orgs.map((o) => (
                        <option key={o.id} value={o.id}>
                          {o.name}
                        </option>
                      ))}
                    </select>
                    <div className="org-switcher-role">
                      <span>Role</span>
                      <span className="org-badge">{activeOrg?.role}</span>
                    </div>
                  </>
                ) : (
                  <button
                    type="button"
                    className="link"
                    onClick={() => go("Organization")}
                  >
                    Create or join org
                  </button>
                )}
              </div>
            )}
            {sections
              .filter(([, names]) => names.some(allowed))
              .map(([heading, names]) => (
                <details key={heading} open>
                  <summary>
                    {heading}
                    <ChevronDown size={13} />
                  </summary>
                  {names.filter(allowed).map((name) => {
                    const Icon = pages[name];
                    return (
                      <button
                        key={name}
                        aria-current={page === name ? "page" : undefined}
                        className={
                          (page === "ATS Score" ? "Resume Analyzer" : page) ===
                          name
                            ? "selected"
                            : ""
                        }
                        onClick={() => go(name)}
                      >
                        <Icon />
                        {labels[name] || name}
                      </button>
                    );
                  })}
                </details>
              ))}
            <button onClick={handleLogout}>
              <LogOut />
              Log out
            </button>
          </aside>
          <main>
            {problem && <p role="alert">{problem}</p>}
            <Suspense fallback={<div className="skeleton">Loading…</div>}>
              <motion.div
                key={page}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.2 }}
              >
                {orgsLoading && !activeOrg ? (
                  <div className="skeleton">Loading workspace...</div>
                ) : (
                  screens[visiblePage]
                )}
              </motion.div>
            </Suspense>
          </main>
          <nav>
            {navItems
              .filter(([n]) => allowed(n))
              .map(([n, label]) => {
                const Icon = pages[n];
                return (
                  <button
                    className={page === n ? "selected" : ""}
                    key={n}
                    onClick={() => go(n)}
                  >
                    <Icon />
                    {label}
                  </button>
                );
              })}
          </nav>
        </div>
      </MotionConfig>
    </Context.Provider>
  );
}
