"""Deterministic, constrained natural-language action parser for Veymant AI.

This module intentionally does NOT call an LLM or expose arbitrary tools.
Only the explicit ``invite_employee`` action is supported in Phase 1.
Server-side RBAC, plan confirmation, idempotency, and audit logging are
enforced by the route layer.
"""

import re
from dataclasses import dataclass, field
from typing import Optional

from email_validator import EmailNotValidError, validate_email

SUPPORTED_ACTION_TYPE = "invite_employee"

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# Explicit role keywords mapped deterministically.
FORBIDDEN_PRIVILEGED_ROLE_RE = re.compile(
    r"\b(?:platform[\s_-]?admin|super[\s_-]?admin|root|superuser|owner|co[\s_-]?owner)\b",
    re.IGNORECASE,
)

ROLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "admin",
        re.compile(
            r"\b(?:an?\s+)?(?:org(?:anization)?\s+)?admin(?:istrator)?\b", re.IGNORECASE
        ),
    ),
    (
        "hr",
        re.compile(
            r"\b(?:an?\s+)?(?:hr|human\s+resources|people\s+ops|people\s+operations)(?:\s+manager|\s+partner|\s+lead|\s+specialist|\s+member|\s+role)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "employee",
        re.compile(
            r"\b(?:an?\s+)?(?:employee|staff|team\s+member|member)\b", re.IGNORECASE
        ),
    ),
]

INVITE_INTENT_RE = re.compile(
    r"\b(?:invite|add\s+(?:a\s+)?(?:new\s+)?(?:team\s+member|employee|member|user)|onboard)\b",
    re.IGNORECASE,
)

DISALLOWED_TOOL_RE = re.compile(
    r"\b(?:delete|drop|remove|terminate|fire|promote|grant|sql|shell|bash|exec|eval|secret|token|password|api\s*key|billing|payroll|salary|transfer\s+ownership)\b",
    re.IGNORECASE,
)

# Optional department / title / name extraction patterns (strict, conservative).
DEPT_RE = re.compile(
    r"\b(?:in|to|for)\s+(?:the\s+)?([A-Za-z][A-Za-z0-9 &/\-]{1,40}?)\s+(?:department|dept|team)\b",
    re.IGNORECASE,
)
TITLE_RE = re.compile(
    r"\b(?:with\s+title|title|as\s+(?:a|an)\s+title)\s*[:=]?\s*[\"']?([A-Za-z][A-Za-z0-9 &/\-]{1,60}?)[\"']?(?=\s+(?:in|to|for|at|,|with)\b|$)",
    re.IGNORECASE,
)
QUOTED_NAME_RE = re.compile(
    r"\b[Ii]nvite\s+([A-Z][a-z]+(?:\s+[A-Z][a-z'\-]+){1,2})\s*[(<]",
)


@dataclass
class ParseResult:
    action_type: str = SUPPORTED_ACTION_TYPE
    supported: bool = True
    escalation_attempt: bool = False
    error_message: Optional[str] = None
    parsed_params: dict[str, Optional[str]] = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    clarification_message: Optional[str] = None
    summary: str = ""


def _clean_email(raw: str) -> Optional[str]:
    try:
        info = validate_email(raw.strip(), check_deliverability=False)
        return info.normalized.lower()
    except EmailNotValidError:
        return None


def _normalize_role(raw: str) -> tuple[Optional[str], bool]:
    """Return (role, is_forbidden_escalation)."""
    text = raw.strip().lower()
    if not text:
        return None, False
    if FORBIDDEN_PRIVILEGED_ROLE_RE.search(text):
        return None, True
    if text in {"owner", "platform_admin", "superadmin"}:
        return None, True
    if text in {"admin", "administrator"}:
        return "admin", False
    if text in {"hr", "human resources", "people ops", "people operations"}:
        return "hr", False
    if text in {"employee", "member", "staff", "team member"}:
        return "employee", False
    return None, False


def _extract_role(instruction: str) -> tuple[Optional[str], bool, bool]:
    """Return (role, is_forbidden_escalation, is_ambiguous)."""
    # Strip email addresses so local-parts/domains (e.g. admin@example.com,
    # owner@example.com) never infer roles or trigger false escalation errors.
    sanitized = EMAIL_RE.sub(" ", instruction)
    if FORBIDDEN_PRIVILEGED_ROLE_RE.search(sanitized):
        return None, True, False

    matched: list[str] = []
    # Prefer the segment after "as" when present to reduce false matches.
    as_match = re.search(r"\bas\s+(.+)$", sanitized, re.IGNORECASE)
    search_text = as_match.group(1) if as_match else sanitized
    # Trim trailing "in the ... team/department" before role match.
    search_text = re.split(
        r"\b(?:in|to|for)\s+(?:the\s+)?[A-Za-z0-9 &/\-]{1,40}?\s+(?:department|dept|team)\b",
        search_text,
        flags=re.IGNORECASE,
    )[0]

    for role_name, pattern in ROLE_PATTERNS:
        if pattern.search(search_text):
            matched.append(role_name)

    if len(matched) > 1:
        return None, False, True
    if len(matched) == 1:
        return matched[0], False, False
    return None, False, False


def _clean_optional(val: Optional[str], max_len: int) -> Optional[str]:
    if not val:
        return None
    cleaned = re.sub(r"\s+", " ", val).strip(" .,;:")
    return cleaned[:max_len] if cleaned else None


def parse_invite_instruction(
    instruction: str,
    override_email: Optional[str] = None,
    override_role: Optional[str] = None,
    override_full_name: Optional[str] = None,
    override_department: Optional[str] = None,
    override_job_title: Optional[str] = None,
) -> ParseResult:
    """Parse a constrained natural-language invite request deterministically."""
    text = (instruction or "").strip()
    if not text:
        return ParseResult(
            supported=False,
            error_message='Provide an instruction such as: "Invite jane@example.com as an employee".',
        )

    # Guard against forbidden destructive/privileged commands in free text.
    if DISALLOWED_TOOL_RE.search(text):
        return ParseResult(
            supported=False,
            error_message=(
                "That action is not supported by Veymant AI. Currently supported action: "
                "invite a user with a valid email and role (employee, hr, or admin)."
            ),
        )

    # Require invite intent unless explicit overrides are completing a prior clarification.
    if not INVITE_INTENT_RE.search(text) and not (override_email or override_role):
        return ParseResult(
            supported=False,
            error_message=(
                "Only invitation instructions are supported in this release. "
                'Try: "Invite jane@example.com as an employee".'
            ),
        )

    emails_found = EMAIL_RE.findall(text)
    if not override_email and len(emails_found) > 1:
        return ParseResult(
            parsed_params={
                "email": None,
                "role": None,
                "full_name": None,
                "department": None,
                "job_title": None,
            },
            missing_fields=["email"],
            clarification_message="Multiple email addresses were detected. Please specify a single email address to invite.",
            summary="Clarification needed: specify one email address",
        )

    # Resolve email
    raw_email = override_email or (emails_found[0] if emails_found else None)
    email = _clean_email(raw_email) if raw_email else None

    # Resolve role
    ambiguous_role = False
    if override_role is not None:
        role, forbidden = _normalize_role(override_role)
    else:
        role, forbidden, ambiguous_role = _extract_role(text)

    if forbidden:
        return ParseResult(
            supported=False,
            escalation_attempt=True,
            error_message=(
                "Privileged roles (owner or platform admin) cannot be assigned through AI invite actions."
            ),
        )

    # Resolve optional metadata
    dept_match = DEPT_RE.search(text)
    title_match = TITLE_RE.search(text)
    name_match = QUOTED_NAME_RE.search(text)

    full_name = _clean_optional(
        override_full_name or (name_match.group(1) if name_match else None), 255
    )
    department = _clean_optional(
        override_department or (dept_match.group(1) if dept_match else None), 100
    )
    job_title = _clean_optional(
        override_job_title or (title_match.group(1) if title_match else None), 120
    )

    params: dict[str, Optional[str]] = {
        "email": email,
        "role": role,
        "full_name": full_name,
        "department": department,
        "job_title": job_title,
    }

    missing: list[str] = []
    prompts: list[str] = []
    if not email:
        missing.append("email")
        prompts.append("a valid email address (for example, jane@example.com)")
    if not role:
        missing.append("role")
        if ambiguous_role:
            prompts.append("a single role (employee, hr, or admin)")
        else:
            prompts.append("a role (employee, hr, or admin)")

    if missing:
        return ParseResult(
            parsed_params=params,
            missing_fields=missing,
            clarification_message=f"Please provide {' and '.join(prompts)} to prepare this invitation.",
            summary="Clarification needed to prepare organization invitation",
        )

    summary_parts = [f"Invite {email} as {role}"]
    if department:
        summary_parts.append(f"in {department}")
    if job_title:
        summary_parts.append(f"({job_title})")
    return ParseResult(
        parsed_params=params,
        missing_fields=[],
        summary=" ".join(summary_parts),
    )
