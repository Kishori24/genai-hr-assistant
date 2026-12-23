import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from app.schemas.job_interview import CandidateInterview
from app.schemas.job_requisition import (
    JobStatusLiteral,
    PublicJobResponse,
    PublicOrganizationInfo,
    _strip_optional,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator

ApplicationStatusLiteral = Literal["applied", "screening", "shortlist_review"]
NextApplicationStageLiteral = Literal["screening", "shortlist_review"]

CONSENT_VERSION = "v1"

SHARED_FIELD_KEYS = (
    "full_name",
    "email",
    "skills",
    "experience_years",
    "education",
    "location",
)

EXCLUDED_PRIVATE_FIELDS = (
    "phone_number",
    "bio",
    "resume_path",
    "resume_text",
    "github_url",
    "linkedin_url",
    "portfolio_url",
    "overall_score",
    "interviews",
)


class SharedProfilePreview(BaseModel):
    full_name: str
    email: str
    skills: list[str]
    experience_years: int
    education: Optional[str] = None
    location: Optional[str] = None


class MyApplicationSummary(BaseModel):
    id: uuid.UUID
    status: ApplicationStatusLiteral
    created_at: datetime
    updated_at: datetime


class ApplicationPreviewResponse(BaseModel):
    organization: PublicOrganizationInfo
    job: PublicJobResponse
    profile_ready: bool
    already_applied: bool
    existing_application: Optional[MyApplicationSummary] = None
    shared_preview: SharedProfilePreview
    preview_token: str
    excluded_fields: list[str]
    consent_version: str
    consent_text: str


class JobApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent_accepted: bool = Field(strict=True)
    consent_version: Literal["v1"]
    preview_token: str = Field(pattern=r"^[0-9a-f]{64}$")
    cover_note: Optional[str] = Field(None, max_length=1500)

    @field_validator("consent_accepted")
    @classmethod
    def require_consent(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError(
                "You must confirm consent to share your selected application fields."
            )
        return value

    @field_validator("cover_note", mode="before")
    @classmethod
    def strip_note(cls, value: Any) -> Any:
        return _strip_optional(value)


class MyApplicationResponse(BaseModel):
    interviews: list[CandidateInterview] = Field(default_factory=list)
    id: uuid.UUID
    organization_name: str
    organization_slug: str
    job_slug: str
    job_title: str
    job_department: Optional[str] = None
    job_location: str
    job_status: JobStatusLiteral
    applicant_full_name: str
    applicant_email: str
    skills: list[str]
    experience_years: int
    education: Optional[str] = None
    location: Optional[str] = None
    cover_note: Optional[str] = None
    shared_fields: list[str]
    consent_version: str
    consented_at: datetime
    status: ApplicationStatusLiteral
    status_updated_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class MyApplicationListResponse(BaseModel):
    items: list[MyApplicationResponse]
    total: int


class ApplicationStageTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(..., ge=1)
    status: NextApplicationStageLiteral


class StaffApplicationJobOption(BaseModel):
    id: uuid.UUID
    title: str
    slug: str
    status: JobStatusLiteral
    application_count: int


class StaffApplicationResponse(BaseModel):
    can_manage_interviews: bool = False
    scheduled_interview: CandidateInterview | None = None
    assigned_to_me: bool = False
    id: uuid.UUID
    organization_id: uuid.UUID
    job_requisition_id: uuid.UUID
    job_title: str
    job_department: Optional[str] = None
    job_location: str
    job_slug: str
    job_status: JobStatusLiteral
    applicant_full_name: str
    applicant_email: str
    skills: list[str]
    experience_years: int
    education: Optional[str] = None
    location: Optional[str] = None
    cover_note: Optional[str] = None
    shared_fields: list[str]
    consent_version: str
    consented_at: datetime
    status: ApplicationStatusLiteral
    revision: int
    next_status: Optional[NextApplicationStageLiteral] = None
    status_updated_by_name: Optional[str] = None
    status_updated_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class StaffApplicationListResponse(BaseModel):
    items: list[StaffApplicationResponse]
    total: int
    status_counts: dict[str, int]
    jobs: list[StaffApplicationJobOption]
