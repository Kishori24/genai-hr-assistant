# Orgix API Documentation

Base path: `/api/v1` (interactive docs at `/docs`, schema at `/openapi.json`).

All routes except `GET /health`, `GET /api/v1/careers/{org_slug}`, `GET /api/v1/careers/{org_slug}/jobs/{job_ref}`, `POST /api/v1/auth/register`, `/login`, `/refresh`, `/forgot-password`, and `/reset-password` require `Authorization: Bearer <access_token>`.

See also: [ARCHITECTURE.md](ARCHITECTURE.md) · [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) · [SECURITY.md](SECURITY.md) · [AI_AGENTS.md](AI_AGENTS.md)

## Existing endpoints (unchanged)

- `GET /health`
- `POST /api/v1/auth/register` (always assigns `candidate`), `/login`, `/refresh`, `/logout`, `/change-password`, `/forgot-password`, `/reset-password`
- `/api/v1/candidates/*` — Owner-scoped candidate profile CRUD
- `/api/v1/interviews/*` — Owner-scoped mock interview lifecycle (requires configured AI key to generate/score)
- `POST /api/v1/workspace/chat` — Streaming NDJSON chat (returns `503` when no AI provider key is set)
- `GET /api/v1/workspace/delete-account/impact` — Returns `{solo_organizations, blocked_organizations}` identifying orgs that will be permanently deleted vs orgs blocking account deletion.
- `POST /api/v1/workspace/delete-account` — Verifies password (`403` on mismatch). **Updated in Phase 1:** acquires sorted PostgreSQL org row locks with bounded retry; returns `409` if caller is the last active `owner` of an org with other active members; requires exact `confirm_delete_organization_ids` matching all affected solo orgs (`409` naming exact solo orgs if missing/mismatched); deletes confirmed solo-member orgs; unlinks user references and marks employee inactive in surviving orgs. Deleting an account removes its submitted applications and clears reviewer links on other applications. Confirmed solo-organization deletion also removes the organization’s applications and requisitions.

## Phase 1 Organization & tenant endpoints (local; not deployed yet)

Non-members receive `404` on `/organizations/{org_id}/...`. Members lacking permission receive `403`.

### Organizations & summary

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/organizations` | Any authenticated | Create org; creator becomes active `owner` + active employee (`201`) |
| `GET` | `/api/v1/organizations` | Any authenticated | List active orgs where user is an active member |
| `GET` | `/api/v1/organizations/{org_id}` | Member | Get org details & caller role |
| `PATCH` | `/api/v1/organizations/{org_id}` | `owner`, `admin` | Update `name`, `industry`, `description` |
| `GET` | `/api/v1/organizations/{org_id}/summary` | Member | Real counts (`active_employees`, `on_leave_employees`, `inactive_employees`, `active_members`, `departments_count`, `role_counts`; staff also get `pending_invitations`, `pending_ai_actions`, `recent_audit_events`) |

### Memberships & employees

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/organizations/{org_id}/members` | Member | List active members |
| `PATCH` | `/api/v1/organizations/{org_id}/members/{membership_id}` | `owner`, `admin` | Update role (`admin` manages `hr`/`employee` only; last active owner protected with `409`) |
| `DELETE` | `/api/v1/organizations/{org_id}/members/{membership_id}` | `owner`, `admin` | Deactivate member & employee (`admin` cannot remove `owner`/`admin`; last active owner protected with `409`) |
| `GET` | `/api/v1/organizations/{org_id}/employees` | Member | Tenant-isolated directory (`q`, `department`, `status`, `skip`, `limit`) + real status counts |
| `GET` | `/api/v1/organizations/{org_id}/employees/{employee_id}` | Member | Fetch single employee within org (`404` across tenants) |
| `PATCH` | `/api/v1/organizations/{org_id}/employees/{employee_id}` | `owner`, `admin`, `hr` | Update name, title, department, location, employee code, status |

### Invitations

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/organizations/{org_id}/invitations` | `owner`, `admin`, `hr` | List invitations (no token hashes or raw tokens returned) |
| `POST` | `/api/v1/organizations/{org_id}/invitations/{invitation_id}/revoke` | `owner`, `admin`, `hr` | Revoke pending invitation within actor's invite authority |
| `POST` | `/api/v1/invitations/preview` | Any authenticated | Preview `{token}` (raw code or `#accept-invite=` URL) only if pending, unexpired, and email matches caller |
| `POST` | `/api/v1/invitations/accept` | Any authenticated | Atomically redeem single-use `{token}` for matching email; creates active membership + employee |

### Orgix AI authorized actions & audit logs

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/organizations/{org_id}/ai/actions/plan` | `owner`, `admin`, `hr` | Parse constrained `{instruction, overrides?}` -> durable plan (`pending_confirmation` or `needs_clarification`; `403` on escalation; `400` on unsupported) |
| `GET` | `/api/v1/organizations/{org_id}/ai/actions` | `owner`, `admin`, `hr` | List recent plans (no raw tokens) |
| `GET` | `/api/v1/organizations/{org_id}/ai/actions/{plan_id}` | `owner`, `admin`, `hr` | Get single org-scoped plan |
| `POST` | `/api/v1/organizations/{org_id}/ai/actions/{plan_id}/confirm` | Plan creator (re-checked role) | Execute with `{idempotency_key}`; returns one-time `invite_code` + `invite_url` on first execution only; same-key retry returns `already_executed: true` with `null` token; different-key replay returns `409` |
| `POST` | `/api/v1/organizations/{org_id}/ai/actions/{plan_id}/cancel` | Creator or `owner` | Cancel pending/clarification plan |
| `GET` | `/api/v1/organizations/{org_id}/audit-logs` | `owner`, `admin`, `hr` | List sanitized tenant audit events |

## Phase 2 slice 1 — Job requisitions & public careers (local; not deployed yet)

### Tenant-scoped recruitment endpoints

Non-members receive `404`; `employee` members receive `403`. All mutations acquire an org row lock (`FOR UPDATE` on PostgreSQL), re-check membership role fresh, require `expected_revision` (returning `409` with refresh-and-review guidance on stale revision or status), perform conditional `UPDATE` rowcount verification with atomic `revision = revision + 1`, and record audit logs. Drafts use an opaque `draft-<hex>` slug; the public slug is generated from the approved title only at publication.

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/organizations/{org_id}/jobs` | `owner`, `admin`, `hr` | Create draft requisition (`201`; starts at `revision: 1`, opaque draft slug; `status` rejected via `extra="forbid"`) |
| `GET` | `/api/v1/organizations/{org_id}/jobs` | `owner`, `admin`, `hr` | List requisitions (`status`, `employment_type`, `q`, `skip`, `limit`; ordered deterministically with `id` tie-breaker) with real `status_counts`, `departments`, and `careers_board_url` |
| `GET` | `/api/v1/organizations/{org_id}/jobs/{job_id}` | `owner`, `admin`, `hr` | Get single org-scoped requisition (`404` across tenants) |
| `PATCH` | `/api/v1/organizations/{org_id}/jobs/{job_id}` | `owner`, `admin`, `hr` | Edit requisition when `draft` or `changes_requested` (required `expected_revision`; `409` on stale revision/status; merged range/currency checks) |
| `POST` | `/api/v1/organizations/{org_id}/jobs/{job_id}/submit` | `owner`, `admin`, `hr` | Transition `draft`/`changes_requested` -> `pending_approval` (required `{expected_revision}`) |
| `POST` | `/api/v1/organizations/{org_id}/jobs/{job_id}/approve` | `owner`, `admin` | Transition `pending_approval` -> `approved` (required `{expected_revision}`, optional `note`) |
| `POST` | `/api/v1/organizations/{org_id}/jobs/{job_id}/request-changes` | `owner`, `admin` | Transition `pending_approval` -> `changes_requested` (required `{expected_revision, note}`) |
| `POST` | `/api/v1/organizations/{org_id}/jobs/{job_id}/publish` | `owner`, `admin` | Transition `approved` -> `published` (required `{expected_revision}`; generates public slug from approved title with collision retry; explicit publication only) |
| `POST` | `/api/v1/organizations/{org_id}/jobs/{job_id}/close` | `owner`, `admin` | Transition `approved`/`published` -> `closed` (required `{expected_revision}`, optional `note`; immediately removes from public board) |

### Public read-only careers endpoints (no authentication required)

Return `404` for inactive/unknown organizations, unknown/cross-org jobs, pre-publication draft slugs, and any status other than `published`. Responses contain only sanitized public fields (no internal UUIDs, `status`, `revision`, `review_notes`, actor names/emails, or audit metadata) and set `applications_enabled: true`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/careers/{org_slug}` | Public board of published openings (`q`, `department`, `location`, `employment_type`, `skip`, `limit`; ordered deterministically with `id` tie-breaker) |
| `GET` | `/api/v1/careers/{org_slug}/jobs/{job_ref}` | Sanitized detail for a single published opening (`job_ref` accepts published slug or UUID) |

## Phase 2 slice 2 — Candidate applications & staff review queue (local; not deployed yet)

### Authenticated candidate application endpoints

`apply-preview` and `POST /applications` require authentication (`Authorization: Bearer <access_token>`), return `404` for unknown/draft/pending/changes_requested/approved/never-published jobs, and return `409` for previously published openings that are now `closed`. Only limited consented snapshot fields (`full_name`, `email`, `skills`, `experience_years`, `education`, `location`, plus optional `cover_note`) are shared; private fields (`phone_number`, `bio`, `resume_path`, `resume_text`, `github_url`, `linkedin_url`, `portfolio_url`, `overall_score`, `interviews`) are excluded.

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/careers/{org_slug}/jobs/{job_ref}/apply-preview` | Any authenticated | Return `{organization, job, profile_ready, already_applied, existing_application, shared_preview, preview_token, excluded_fields, consent_version, consent_text}` |
| `POST` | `/api/v1/careers/{org_slug}/jobs/{job_ref}/applications` | Any authenticated | Create one snapshot per applicant and job (`201`). Send `consent_accepted: true`, `consent_version: "v1"`, the exact `preview_token` and an optional `cover_note` (up to 1,500 characters). |
| `GET` | `/api/v1/applications/me` | Any authenticated | Account-scoped `My Applications` list (`skip`, `limit`; ordered `created_at DESC, id DESC`), excluding internal reviewer IDs/names and internal `job_requisition_id` |

Display the shared fields, exclusions and consent text from the same preview. Keep the token in memory. The server compares it to the current disclosure under lock and copies only the verified fields. A private-only edit does not invalidate the preview.

- `422` covers missing or malformed tokens, missing or unsupported consent versions, anything other than boolean `true` for consent, and extra properties.
- `409` covers a changed preview, missing profile, duplicate application or previously published opening that has closed. On a changed preview, discard the old consent, fetch a new preview and require explicit consent again. Never retry automatically with a refreshed token.
- The staff audit endpoint returns `actor_user_id: null` and `actor_name: null` for `job_application.submitted`, including older records. Stage changes identify the staff reviewer.

### Tenant-scoped staff application review queue

Non-members receive `404`; `employee` members receive `403`. Stage transitions acquire an org row lock (`FOR UPDATE` on PostgreSQL), re-check membership role fresh, require `expected_revision` and `status`, strictly enforce `applied -> screening -> shortlist_review` (`409` otherwise), verify conditional `UPDATE` rowcount with `revision = revision + 1`, and write sanitized `job_application.stage_changed` audit logs (no applicant PII). No automated hiring or rejection endpoints exist.

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/organizations/{org_id}/applications` | `owner`, `admin`, `hr` | List org-scoped application snapshots (`job_id`, `status`, `skip`, `limit`; invalid/cross-org `job_id` returns `404`) with `status_counts` and `jobs` filter options |
| `GET` | `/api/v1/organizations/{org_id}/applications/{application_id}` | `owner`, `admin`, `hr` | Fetch single org-scoped application snapshot (`404` across tenants) |
| `POST` | `/api/v1/organizations/{org_id}/applications/{application_id}/stage` | `owner`, `admin`, `hr` | Advance stage (`{expected_revision, status: "screening" | "shortlist_review"}`; `extra="forbid"`) strictly `applied -> screening -> shortlist_review` |

## Phase 3 hiring interviews

Staff use `/api/v1/organizations/{org_id}/applications/{application_id}/interviews` for shortlisted applications. GET returns eligible staff, application revision and interview history. POST schedules with the application revision in `expected_revision`, an offset-aware ISO `starts_at`, integer `duration_minutes` (15–180), `interviewer_user_id` and plain-text `meeting_details`.

POST to `/{interview_id}/reschedule`, `/cancel` or `/complete` under that interview ID with its current `expected_revision`. Rescheduling also requires the booking fields. Completion requires a `scorecard` with integer ratings (1–5) for `role_skills`, `problem_solving`, `communication` and a corresponding nonempty `_evidence` string for each. Refresh on 409 before retrying. Applicants receive schedule data via their existing My Applications endpoint.

## Phase 4 leave management

Use the authenticated base path `/api/v1/organizations/{org_id}/leave`. GET with `?year=YYYY` for policy, personal history and authorized pending queue. POST `/policy` with year, allowance, holidays (ISO dates) and expected_revision (0 for first setup). POST `/preview` with prompt or kind, start_date and end_date. POST `/requests` with the exact request_id, token, kind, start_date and end_date from the preview. POST `/requests/{id}/approve`, `/reject` or `/cancel` for decisions. Re-preview on conflict.

## Phase 4 attendance and helpdesk

All routes below require an active employee under `/api/v1/organizations/{org_id}`.

- GET `/attendance?offset=0` returns 20 recent entries, the active clock, approved month total and authorized review queue. POST `/attendance/clock-in` starts the clock. POST `/attendance/{id}/clock-out`, `/submit` or `/review` with expected_revision. A submission may include correction with start, end (offset-aware) and reason. Review requires decision approve or return, with a note required for returns.
- GET `/helpdesk` returns current policies, personal questions and the authorized staff queue. POST `/helpdesk/articles` with title, content and expected_version (zero for a new title). POST `/helpdesk/search` or `/helpdesk/requests` with text. Staff post text to `/helpdesk/requests/{id}/answer` to close a request.

## Reporting lines and notifications

GET `/api/v1/organizations/{org_id}/reporting` returns the current employee tree. Staff POST to `/reporting/{employee_id}` under the same organization with manager_id and expected_manager_id (nullable). Reload on 409. GET `/api/v1/organizations/{org_id}/activity` returns pending staff counts and up to five recent personal updates.

## Shift scheduling and Android self-service

GET `/api/v1/organizations/{org_id}/shifts` returns current and upcoming assignments including cancellations. Staff may request `?mine=true` for the personal view. POST to the base path with employee_id and offset-aware starts_at and ends_at. POST to `/{shift_id}/reschedule` with the same fields and expected_revision or `/{shift_id}/cancel` with expected_revision. Only authorized staff may change future assignments. Approval of overlapping leave requires moving or cancelling the shift first.


## Policy review under /api/v1/organizations/{org_id}/helpdesk

GET returns current articles and staff-only history and proposals. POST /require-review enables mandatory review for the owner. POST /proposals accepts the /articles payload (title, content, expected_version, optional effective_on and expires_on as UTC dates). POST /proposals/{id}/approve publishes atomically as another admin or owner. POST /proposals/{id}/dismiss discards a pending submission as its author or a reviewer. Stale versions return 409. POST /search returns checked_at and exact excerpt references.


## Leave source approval

GET /api/v1/organizations/{org_id}/leave?year=YYYY returns rule (no source, clarification error or an exact versioned proposal) and policy.source_version. Owners and admins can POST /policy under this leave route with source_version, allowance, expected_revision, year and holidays. The backend re-reads the tenant article and compares the version and amount. A linked policy cannot silently revert to manual mode. Preview responses include source evidence. Submit only the original request fields and token. Preview, submission and approval reject stale bindings with 409.

GET and POST /api/v1/organizations/{org_id}/setup are owner/admin scoped and revision checked. GET /api/v1/organizations/{org_id}/operations/brief returns fresh role-filtered counts and checked_at. POST /api/v1/workspace/chat optionally accepts allow_read_tools and can emit a terminal tool event.

Under /api/v1/organizations/{org_id}/applications/{application_id}/offer, GET retrieves staff review, POST proposes terms and POST /issue, /return, /withdraw and /onboard apply explicit decisions. Candidates use /api/v1/applications/me/{application_id}/offer and POST /accept or /decline. Mutations require expected_revision. Dates are UTC.
