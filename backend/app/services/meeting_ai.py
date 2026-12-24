"""AI-powered meeting coordination and consent-gated transcript summarization.

Uses the real configured OpenAI/Anthropic provider via ``llm_service``.
- For natural-language scheduling coordination: uses live LLM when configured (`mode="ai"`).
  When unconfigured, uses a transparent local structured parser (`mode="local_parser"`)
  and explicitly reports missing LLM configuration.
- For transcript summaries, minutes, and action item extraction: strictly requires a live LLM
  and raises ``AIUnavailableError`` when unconfigured (never fabricates AI summaries).
"""

import re
from datetime import datetime, timedelta, timezone

from app.models.meeting import MEETING_TYPES
from app.services.llm_service import llm_service


class AIUnavailableError(RuntimeError):
    def __init__(self, message: str, missing_config: list[str]):
        super().__init__(message)
        self.missing_config = missing_config


_TYPE_KEYWORDS: list[tuple[str, str]] = [
    ("exit_interview", r"\bexit\s+interview\b"),
    (
        "performance_review",
        r"\bperformance\s+(?:review|check[\s\-]?in|eval(?:uation)?)\b",
    ),
    ("one_on_one", r"\b(?:1\s*:\s*1|one[\s\-]on[\s\-]one|catch[\s\-]?up)\b"),
    ("induction", r"\b(?:induction|onboarding\s+welcome|orientation)\b"),
    ("team_meeting", r"\bteam\s+(?:meeting|sync|standup|huddle)\b"),
    ("hr_meeting", r"\bhr\s+meeting\b"),
]

_ISO_RANGE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}:\d{2})\s*(?:to|–|-)\s*(?:(\d{4}-\d{2}-\d{2})[T\s])?(\d{1,2}:\d{2})\s*(UTC|Z)?",
    re.IGNORECASE,
)
_ISO_START_DUR_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}:\d{2})(?:\s*(UTC|Z))?",
    re.IGNORECASE,
)
_REL_DAY_TIME_RE = re.compile(
    r"\b(today|tomorrow|next\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b.*?\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\bfor\s+(\d+(?:\.\d+)?)\s*(hours?|hrs?|hr|minutes?|mins?|min)\b",
    re.IGNORECASE,
)
_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def _clean_type(raw: str | None) -> str:
    if raw in MEETING_TYPES:
        return raw
    return "hr_meeting"


def _local_parse_meeting(
    instruction: str, employees: list[dict], now_utc: datetime
) -> dict:
    """Transparent deterministic fallback parser when no LLM API key is configured."""
    text = instruction.strip()
    lower = text.lower()

    if re.search(r"\b(?:cancel|delete|call off)\b", lower):
        intent = "cancel"
    elif re.search(r"\b(?:reschedule|move|postpone)\b", lower):
        intent = "reschedule"
    elif re.search(r"\b(?:check|available|availability|free)\b", lower):
        intent = "check_availability"
    else:
        intent = "schedule"

    meeting_type = "hr_meeting"
    for mtype, pattern in _TYPE_KEYWORDS:
        if re.search(pattern, text, re.IGNORECASE):
            meeting_type = mtype
            break

    matched_ids: list[str] = []
    for emp in employees:
        name = (emp.get("name") or "").strip()
        if not name:
            continue
        if re.search(r"\b" + re.escape(name.lower()) + r"\b", lower):
            matched_ids.append(emp["id"])
        else:
            first = name.split()[0]
            if len(first) >= 3 and re.search(
                r"\b" + re.escape(first.lower()) + r"\b", lower
            ):
                # Avoid ambiguous first-name matches.
                if (
                    sum(
                        1
                        for other in employees
                        if (other.get("name") or "").split()[0:1] == [first]
                    )
                    == 1
                ):
                    matched_ids.append(emp["id"])

    duration = timedelta(minutes=30)
    dur_match = _DURATION_RE.search(text)
    if dur_match:
        qty = float(dur_match.group(1))
        unit = dur_match.group(2).lower()
        duration = (
            timedelta(hours=qty) if unit.startswith("h") else timedelta(minutes=qty)
        )

    starts_at: datetime | None = None
    ends_at: datetime | None = None

    range_match = _ISO_RANGE_RE.search(text)
    if range_match:
        d1, t1, d2, t2, _ = range_match.groups()
        try:
            starts_at = datetime.strptime(f"{d1} {t1}", "%Y-%m-%d %H:%M").replace(
                tzinfo=timezone.utc
            )
            ends_at = datetime.strptime(f"{d2 or d1} {t2}", "%Y-%m-%d %H:%M").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            starts_at = ends_at = None
    else:
        iso_match = _ISO_START_DUR_RE.search(text)
        if iso_match:
            d1, t1, _ = iso_match.groups()
            try:
                starts_at = datetime.strptime(f"{d1} {t1}", "%Y-%m-%d %H:%M").replace(
                    tzinfo=timezone.utc
                )
                ends_at = starts_at + duration
            except ValueError:
                starts_at = ends_at = None
        else:
            rel_match = _REL_DAY_TIME_RE.search(text)
            if rel_match:
                day_tok, hh, mm, ampm = rel_match.groups()
                hour = int(hh)
                minute = int(mm or 0)
                if ampm:
                    ap = ampm.lower()
                    if ap == "pm" and hour < 12:
                        hour += 12
                    elif ap == "am" and hour == 12:
                        hour = 0
                base_date = now_utc.date()
                day_lower = day_tok.lower()
                if day_lower == "tomorrow":
                    target_date = base_date + timedelta(days=1)
                elif day_lower == "today":
                    target_date = base_date
                else:
                    target_wd = _WEEKDAYS[day_lower.split()[-1]]
                    days_ahead = (target_wd - base_date.weekday()) % 7 or 7
                    target_date = base_date + timedelta(days=days_ahead)
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    starts_at = datetime(
                        target_date.year,
                        target_date.month,
                        target_date.day,
                        hour,
                        minute,
                        tzinfo=timezone.utc,
                    )
                    ends_at = starts_at + duration

    quoted = re.search(r'"([^"]{2,120})"', text)
    if quoted:
        title = quoted.group(1).strip()
    else:
        label_map = {
            "hr_meeting": "HR meeting",
            "one_on_one": "1:1 meeting",
            "induction": "Induction session",
            "team_meeting": "Team meeting",
            "performance_review": "Performance review",
            "exit_interview": "Exit interview",
        }
        title = label_map[meeting_type]

    missing: list[str] = []
    if intent in ("schedule", "check_availability"):
        if not matched_ids:
            missing.append("participant_ids")
        if not starts_at or not ends_at:
            missing.append("starts_at")

    return {
        "mode": "local_parser",
        "ai_configured": False,
        "source_model": None,
        "missing_config": llm_service.missing_config_vars(),
        "intent": intent,
        "title": title,
        "meeting_type": meeting_type,
        "starts_at": (
            starts_at.isoformat().replace("+00:00", "Z") if starts_at else None
        ),
        "ends_at": ends_at.isoformat().replace("+00:00", "Z") if ends_at else None,
        "participant_ids": list(dict.fromkeys(matched_ids)),
        "location_or_link": None,
        "agenda": None,
        "missing_fields": missing,
        "explanation": (
            "Live AI provider is not configured; parsed locally with structured rules (no LLM call). "
            "Review and confirm before saving."
        ),
    }


async def coordinate_meeting_nl(
    instruction: str,
    employees: list[dict],
    now_utc: datetime,
    existing_meetings: list[dict],
) -> dict:
    """Coordinate a meeting instruction via live LLM when configured, else transparent local parser."""
    if not llm_service.is_configured():
        return _local_parse_meeting(instruction, employees, now_utc)

    valid_ids = {emp["id"] for emp in employees}
    system = (
        "You are Veymant AI, an enterprise HR meeting coordinator. "
        "Parse the HR user's instruction into a single JSON object. "
        "Never invent employee IDs, calendar availability, or meeting URLs. "
        "Use UTC ISO-8601 timestamps ending in Z."
    )
    user = (
        f"Current UTC time: {now_utc.isoformat()}Z\n"
        f"Allowed meeting_type values: {', '.join(MEETING_TYPES)}\n"
        f"Active employees (use ONLY these ids): {employees[:100]}\n"
        f"Visible upcoming meetings: {existing_meetings[:50]}\n"
        f"Instruction: {instruction}\n\n"
        "Return JSON with keys:\n"
        "- intent: 'schedule' | 'reschedule' | 'cancel' | 'check_availability'\n"
        "- title: string\n"
        "- meeting_type: one of allowed values\n"
        "- starts_at: ISO-8601 UTC string or null\n"
        "- ends_at: ISO-8601 UTC string or null\n"
        "- participant_ids: array of exact employee ids from list above\n"
        "- target_meeting_id: exact meeting id if reschedule/cancel else null\n"
        "- location_or_link: user-provided room or URL only, else null\n"
        "- agenda: short string or null\n"
        "- missing_fields: array of missing required field names\n"
        "- explanation: brief summary for HR confirmation"
    )
    parsed = await llm_service.complete_json(system, user, max_tokens=700)
    intent = parsed.get("intent")
    if intent not in ("schedule", "reschedule", "cancel", "check_availability"):
        intent = "schedule"
    raw_parts = (
        parsed.get("participant_ids")
        if isinstance(parsed.get("participant_ids"), list)
        else []
    )
    participant_ids = [str(pid) for pid in raw_parts if str(pid) in valid_ids]
    missing = [
        str(f) for f in (parsed.get("missing_fields") or []) if isinstance(f, str)
    ]
    if (
        intent in ("schedule", "check_availability")
        and not participant_ids
        and "participant_ids" not in missing
    ):
        missing.append("participant_ids")
    return {
        "mode": "ai",
        "ai_configured": True,
        "source_model": llm_service.model,
        "missing_config": [],
        "intent": intent,
        "title": str(parsed.get("title") or "HR meeting").strip()[:140],
        "meeting_type": _clean_type(parsed.get("meeting_type")),
        "starts_at": parsed.get("starts_at"),
        "ends_at": parsed.get("ends_at"),
        "participant_ids": list(dict.fromkeys(participant_ids)),
        "target_meeting_id": parsed.get("target_meeting_id"),
        "location_or_link": (
            str(parsed["location_or_link"]).strip()[:500]
            if parsed.get("location_or_link")
            else None
        ),
        "agenda": (
            str(parsed["agenda"]).strip()[:1500] if parsed.get("agenda") else None
        ),
        "missing_fields": missing,
        "explanation": str(
            parsed.get("explanation")
            or "Review the proposed meeting before confirming."
        )[:500],
    }


async def summarize_meeting_transcript(
    *,
    title: str,
    meeting_type: str,
    transcript_text: str,
    employees: list[dict],
) -> dict:
    """Generate structured minutes & action items using a real LLM. Never fakes AI output."""
    if not llm_service.is_configured():
        missing = llm_service.missing_config_vars()
        raise AIUnavailableError(
            f"Live AI provider is not configured. Set {', '.join(missing)} to generate AI meeting minutes, "
            "or enter manual minutes instead.",
            missing,
        )

    valid_ids = {emp["id"] for emp in employees}
    system = (
        "You are Veymant AI producing factual, concise Minutes of Meeting from a consented transcript. "
        "Include ONLY statements grounded in the transcript. Never invent decisions or assignees."
    )
    user = (
        f"Meeting title: {title}\n"
        f"Meeting type: {meeting_type}\n"
        f"Participants (use ONLY these ids for assignees): {employees[:50]}\n\n"
        f"Transcript:\n{transcript_text[:24000]}\n\n"
        "Return JSON with:\n"
        "- summary: string (concise factual summary)\n"
        "- decisions: string (bulleted decisions made, or empty string if none)\n"
        "- action_items: array of objects {title: string, assignee_employee_id: id|null, due_date: 'YYYY-MM-DD'|null}"
    )
    data = await llm_service.complete_json(system, user, max_tokens=1400)
    summary = str(data.get("summary") or "").strip()
    if not summary:
        raise ValueError("AI provider returned an empty meeting summary.")

    raw_items = (
        data.get("action_items") if isinstance(data.get("action_items"), list) else []
    )
    cleaned_items = []
    for item in raw_items[:25]:
        if not isinstance(item, dict):
            continue
        item_title = str(item.get("title") or "").strip()[:240]
        if len(item_title) < 2:
            continue
        assignee = (
            str(item.get("assignee_employee_id"))
            if item.get("assignee_employee_id")
            else None
        )
        if assignee not in valid_ids:
            assignee = None
        due_date = str(item.get("due_date")).strip() if item.get("due_date") else None
        if due_date and not re.match(r"^\d{4}-\d{2}-\d{2}$", due_date):
            due_date = None
        cleaned_items.append(
            {
                "title": item_title,
                "assignee_employee_id": assignee,
                "due_date": due_date,
            }
        )

    return {
        "summary": summary[:8000],
        "decisions": str(data.get("decisions") or "").strip()[:4000] or None,
        "action_items": cleaned_items,
        "source_model": llm_service.model,
    }
