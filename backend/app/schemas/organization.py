import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

OrgRoleLiteral = Literal["owner", "admin", "hr", "employee"]
EmployeeStatusLiteral = Literal["active", "on_leave", "inactive"]


class OrganizationCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    industry: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=1000)

    @field_validator("name", "industry", "description", mode="before")
    @classmethod
    def strip_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value


class OrganizationUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    industry: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=1000)

    @field_validator("name", "industry", "description", mode="before")
    @classmethod
    def strip_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value


class OrganizationResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    industry: Optional[str] = None
    description: Optional[str] = None
    is_active: bool
    role: OrgRoleLiteral
    membership_id: uuid.UUID
    employee_count: int = 0
    member_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MembershipResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: uuid.UUID
    full_name: str
    email: str
    role: OrgRoleLiteral
    status: str
    created_at: datetime
    updated_at: datetime


class MembershipRoleUpdate(BaseModel):
    role: OrgRoleLiteral


class EmployeeResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    membership_id: Optional[uuid.UUID] = None
    employee_code: Optional[str] = None
    full_name: str
    email: str
    job_title: Optional[str] = None
    department: Optional[str] = None
    location: Optional[str] = None
    role: Optional[str] = None
    status: EmployeeStatusLiteral
    joined_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class EmployeeDirectoryResponse(BaseModel):
    items: list[EmployeeResponse]
    total: int
    active_count: int
    on_leave_count: int
    inactive_count: int
    departments: list[str]


class EmployeeUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=255)
    employee_code: Optional[str] = Field(None, max_length=40)
    job_title: Optional[str] = Field(None, max_length=120)
    department: Optional[str] = Field(None, max_length=100)
    location: Optional[str] = Field(None, max_length=160)
    status: Optional[EmployeeStatusLiteral] = None

    @field_validator(
        "full_name",
        "employee_code",
        "job_title",
        "department",
        "location",
        mode="before",
    )
    @classmethod
    def strip_optional(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value

    @field_validator("status", mode="before")
    @classmethod
    def reject_null_status(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Status cannot be null")
        return value


class OrganizationSummaryResponse(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    role: OrgRoleLiteral
    active_employees: int
    on_leave_employees: int
    inactive_employees: int
    total_employees: int
    active_members: int
    departments_count: int
    role_counts: dict[str, int]
    pending_invitations: Optional[int] = None
    pending_ai_actions: Optional[int] = None
    recent_audit_events: Optional[int] = None
    computed_at: datetime


class InvitationResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    role: OrgRoleLiteral
    department: Optional[str] = None
    job_title: Optional[str] = None
    status: str
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime


class InvitationTokenRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=512)

    @field_validator("token", mode="before")
    @classmethod
    def normalize_token(cls, value: Any) -> Any:
        if isinstance(value, str):
            raw = value.strip()
            # Accept either the raw code or a full invite URL containing #accept-invite=<code>
            if "accept-invite=" in raw:
                fragment = raw.split("#", 1)[-1]
                for part in fragment.split("&"):
                    if part.startswith("accept-invite="):
                        return part.split("=", 1)[1].strip()
            return raw
        return value


class InvitationPreviewResponse(BaseModel):
    organization_name: str
    email: str
    role: OrgRoleLiteral
    department: Optional[str] = None
    job_title: Optional[str] = None
    expires_at: datetime


class AIActionOverrides(BaseModel):
    email: Optional[EmailStr] = None
    role: Optional[str] = None
    full_name: Optional[str] = Field(None, max_length=255)
    department: Optional[str] = Field(None, max_length=100)
    job_title: Optional[str] = Field(None, max_length=120)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip().lower()
            return stripped if stripped else None
        return value


class AIActionPlanRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=500)
    overrides: Optional[AIActionOverrides] = None


class AIActionPlanResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    action_type: str
    raw_instruction: str
    status: str
    parsed_params: dict[str, Any]
    missing_fields: list[str]
    clarification_message: Optional[str] = None
    summary: str
    expires_at: datetime
    confirmed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    executed_at: Optional[datetime] = None
    result_summary: dict[str, Any]
    created_at: datetime


class AIActionConfirmRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=8, max_length=128)

    @field_validator("idempotency_key", mode="before")
    @classmethod
    def strip_key(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class AIActionConfirmResponse(BaseModel):
    plan: AIActionPlanResponse
    already_executed: bool = False
    invitation: Optional[InvitationResponse] = None
    # One-time handoff fields returned only on first execution, never stored or logged.
    invite_code: Optional[str] = None
    invite_url: Optional[str] = None


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    actor_user_id: Optional[uuid.UUID] = None
    actor_name: Optional[str] = None
    action: str
    target_type: str
    target_id: Optional[str] = None
    metadata_json: dict[str, Any]
    created_at: datetime
