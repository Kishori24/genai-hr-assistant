# Orgix

**Hire Smarter. Manage Effortlessly. Work Humanly.**

Orgix is a multi-tenant AI-powered HR workspace built on a FastAPI backend, a React/Vite/TypeScript web frontend, and an existing native Android Jetpack Compose client (no iOS app yet).

## Run a local AI demonstration

Use synthetic data only. On Windows x64 with Python 3.11+, install the backend requirements and run `python backend/local_demo.py` from the repository root. The first launch retrieves and verifies about 520 MB of [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13649) and [Qwen2.5 0.5B Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF). Cached files stay in the Windows local application data directory under Orgix/LocalAI. The launcher starts a private model server and an isolated API with a fresh SQLite database. Closing the launcher discards that database. Browser storage is separate, so use a private browser window.

In a second PowerShell terminal, run the following from the project root.

```powershell
npm.cmd --prefix web ci
$env:VITE_API_URL = 'http://127.0.0.1:8012'
npm.cmd --prefix web run dev -- --host 127.0.0.1 --port 4174 --strictPort
```

Open [Orgix locally](http://127.0.0.1:4174), register a synthetic account and create an organization. Ask for an onboarding explanation, then try “What needs my attention today?” and a published policy question. Model answers can be wrong. The small CPU model has a 2,600-byte chat history limit and a 300-token reply limit. Model tool calls may request only a brief, policy lookup or leave overview. Orgix checks access and reads live data separately. Invitations and other writes use the application’s existing permissions and review steps.

### AI deployment boundary

The launcher keeps model traffic on loopback, disables the runtime web UI and MCP proxy, and gives the runtime no built-in tools or cloud keys. The application never reads Codex credentials. Local mode is rejected outside development. Production must use its own approved backend provider. Choose `LLM_PROVIDER` and `LLM_MODEL` server-side. OpenAI, Anthropic and Gemini use their respective API key variables. The enterprise option requires an approved OpenAI-compatible HTTPS base URL and a separate credential. There is no automatic fallback. Never put secrets in Vite. Avoid sending HR records to free-tier services that permit provider review or training.

## Web release

- **Service endpoints**
  - Web frontend: [genai-hr-assistant-web.vercel.app](https://genai-hr-assistant-web.vercel.app)
  - API: `https://genai-hr-backend-production.up.railway.app` (`genai-hr-backend` in Railway project `adorable-growth`, using its existing `Postgres` service).
- **Available workflows**
  - Employees supports reviewed, create-only CSV imports. Assignments supports goals, learning, feedback, compliance and handovers with employee evidence and staff review.
  - Payroll publishes monthly statements after independent approval and accepts discrepancies. It does not calculate statutory tax or execute payments.
  - HR Vault stores new files in PostgreSQL unless an explicit persistent document directory is configured. Include documents in database backup capacity planning.
  - Offers require independent issuance and private candidate acceptance before HR can create onboarding checklists for members.
  - Chat generation and outbound email each require separate provider configuration. Policy retrieval, live operational counts and the reviewed invitation workflow run without a cloud model.
  - In **Recruitment → Applications**, open **Manage interviews** on a shortlisted application. Choose an eligible interviewer, a local start time and a duration, then supply a room or meeting link. Rescheduling and cancellation update **My Applications**. Send invitations separately. Orgix does not yet connect to external calendars.
  - At the scheduled start, the assigned staff member can submit a final scorecard with ratings and evidence for three job-related criteria. The applicant sees the appointment status only. The scorecard never makes a hiring decision. Personal Interview Prep stays separate.
  - Migration `e5f6a7b8c9d0` adds hiring interviews and scorecards after `d4e5f6a7b8c9`. These changes are local to the backend and web app.
  - Additive SQLAlchemy models & Alembic lineage: `b2c3d4e5f6a7` (revises `a1b2c3d4e5f6`: `organizations`, `organization_memberships`, `employees`, `organization_invitations`, `ai_action_plans`, `audit_logs`), `c3d4e5f6a7b8` (revises `b2c3d4e5f6a7`: `job_requisitions`), and `d4e5f6a7b8c9` (revises `c3d4e5f6a7b8`: `job_applications`). The current local head is `3ae1f2a3b4c5`. See DEPLOYMENT.md before rolling out.
  - Multi-tenant FastAPI APIs with server-resolved RBAC (`owner`, `admin`, `hr`, `employee`), tenant-isolated employee directory, real summary metrics, and owner safety on role updates, removals, and account deletion.
  - First real authorized Orgix AI action: deterministic constrained invite planner (`"Invite jane@example.com as an employee"`), durable preview/clarification plans, explicit confirmation/cancellation, idempotent execution, single-use short-lived invitations, one-time copyable link/code handoff (no real emails sent), anti-spoofing email matching, and sanitized audit logs.
  - **Phase 2 slice 1 — Job requisitions & public careers board:** validated tenant-scoped requisitions (`title`, `department`, `description`, `skills`, `headcount`, `location`, `employment_type`, `experience_level`/years, optional salary range & ISO-3 currency), strict conditional workflow (`draft -> pending_approval -> approved/changes_requested -> published -> closed`) with HR draft/edit/submit and explicit owner/admin review/publish/close, audited actions, and unauthenticated `/api/v1/careers/{org_slug}` board & detail exposing only published openings with sanitized fields.
  - **Phase 2 slice 2 — Candidate applications and human review.** Open a published job, sign in or register, and return to the same opening after onboarding. Review the shared fields and optional note before consenting. A change to shared profile data requires a fresh preview and consent. Track progress in **My Applications**.
  - Owners, admins and HR can filter **Recruitment → Applications** by job or stage and advance a snapshot from Applied to Screening to Shortlist Review. A composite foreign key keeps each application with its opening’s organization. Submission audits omit the applicant’s account ID and live name. Resume parsing, AI ranking and hiring decisions remain outside this increment.
  - React web shell integration: Organization switcher, Organization, Employees, Recruitment (`Requisitions` + `Applications` tabs) & `My Applications` pages, public `#careers/<org_slug>` / `#careers/<org_slug>/<job_slug>` hash views (compatible with `#reset-password=` and `#accept-invite=`), Orgix AI Actions panel (also accessible inside AI Assistant), real server-backed Analytics (replacing fabricated sample data), and graceful fallback when talking to an older backend.
  - Existing candidate profile, Resume Analyzer preview, Interview Prep, Job Description Generator, Documents (browser IndexedDB), History, and Settings preserved intact.
  - Native Android now includes employee self-service under My work for organization members.

## Documentation index

- [API_DOCUMENTATION.md](API_DOCUMENTATION.md) — Current REST API contract
- [SETUP.md](SETUP.md) — Existing Windows/local setup reference

## Quick start (local)

Requirements: Python 3.11+, Node.js 18+.

```powershell
# Backend (local SQLite)
$env:DATABASE_URL = "sqlite:///./genai_hr.db"
$env:JWT_SECRET_KEY = "replace-this-with-a-long-random-secret"
$env:FRONTEND_URL = "http://localhost:5173"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# Web frontend
$env:VITE_API_URL = "http://localhost:8000"
npm.cmd --prefix web run dev
```

Interactive OpenAPI docs run at `http://127.0.0.1:8000/docs`. See [TESTING.md](TESTING.md) and [DEPLOYMENT.md](DEPLOYMENT.md) for verification commands and production prerequisites.

## Phase 4 leave management

In the web workspace, open **Leave** and configure the calendar year as an owner or administrator. Set paid days and holidays explicitly. Employees can ask Orgix AI for leave next Monday and Tuesday or select dates. Review the dates before submitting. A different owner, admin or HR member approves or rejects each request. The dashboard reflects reservations, decisions and cancellations after refresh.

## Phase 4 attendance and helpdesk

Open **Attendance** to clock in or out. Review the recorded interval before submitting it, or send corrected times and an explanation. A different staff member approves the entry or returns it with a note. Only approved intervals count toward the monthly total.

In **HR Helpdesk**, search current company policies or send a question to the organization?s staff. Owners, admins and HR can publish policies and respond to employees. Do not submit sensitive grievances through this general queue. These features are local to FastAPI and React.

## Reporting lines and notifications

Open Employees ? Organization chart to explore direct reports. Staff can assign or clear managers. This changes reporting relationships only. The notification bell links to pending staff work and recent employee decisions. Notifications refresh on focus and when the menu opens.

## Shift scheduling and Android self-service

Staff use Attendance ? Schedule shift to assign future shifts. Overnight shifts are supported. Employees see only their schedule. My work on Android shows organizations, upcoming shifts, clock events, recorded-time submission, leave previews and requests, and policy search with staff replies. Use the web workspace for scheduling, time corrections, approvals and policy publishing. Production needs the new backend and migrations before organization tools become available.

### Android test artifact

The Railway-configured debug build is available locally at `android/app/build/outputs/apk/debug/Orgix-debug.apk`. The CPH2691 received the normal package using an in-place update. The separate local test app was removed after testing. Production publication and the GitHub push are pending completion and verification of the full product.


## Web policy review

Under HR Helpdesk, staff can import UTF-8 text, edit a policy and submit it for review. A different administrator or owner can approve. Owners can opt into mandatory review for future publications. This is a one-way setting in this release, so assign a second administrator first. See [workflow notes](HR_AUTOMATION.md).


## Document-backed leave allowances

In HR Helpdesk publish a policy titled `Paid leave 2027` (replace 2027 with the current or next UTC year). Use a single unconditional sentence such as `Employees receive 18 paid leave days annually.` In Leave, select the matching year, check the quoted text, enter holidays and explicitly approve the proposed days. A separate reviewer still approves each request. Manual policies keep working until linked. Conditional documents require HR clarification.

See [web launch checkpoint](WEB_CHECKPOINT.md) for current verification, external dependencies and remaining work.

Recruitment supports interview scorecards and independent offer review. Candidates respond in My Applications. Once the candidate has joined through the invitation flow, staff can start the onboarding checklist from an accepted offer.
