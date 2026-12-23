import re
import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

JobStatusLiteral = Literal[
    "draft",
    "pending_approval",
    "changes_requested",
    "approved",
    "published",
    "closed",
]
EmploymentTypeLiteral = Literal[
    "full_time",
    "part_time",
    "contract",
    "internship",
    "temporary",
]
ExperienceLevelLiteral = Literal[
    "entry",
    "mid",
    "senior",
    "lead",
    "executive",
]

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _normalize_skills(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = value.split(",")
    elif isinstance(value, list):
        raw_items = value
    else:
        raise ValueError("Skills must be a list of strings")

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            raise ValueError("Each skill must be a string")
        skill = " ".join(item.strip().split())
        if not skill:
            continue
        if len(skill) > 60:
            raise ValueError("Each skill must be 60 characters or fewer")
        key = skill.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(skill)
    if len(cleaned) > 30:
        raise ValueError("Enter up to 30 skills")
    return cleaned


def _strip_optional(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return value


def _strip_required(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    return value


def _normalize_currency(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip().upper()
        if not stripped:
            return None
        if not CURRENCY_RE.match(stripped):
            raise ValueError(
                "Currency must be a 3-letter ISO code (e.g., USD, INR, EUR)"
            )
        return stripped
    return value


def _validate_bounds(
    exp_min: Optional[int],
    exp_max: Optional[int],
    salary_min: Optional[int],
    salary_max: Optional[int],
    salary_currency: Optional[str],
) -> None:
    if exp_min is not None and exp_max is not None and exp_max < exp_min:
        raise ValueError(
            "Maximum experience years must be greater than or equal to minimum experience years"
        )
    if salary_min is not None and salary_max is not None and salary_max < salary_min:
        raise ValueError(
            "Maximum salary must be greater than or equal to minimum salary"
        )
    has_salary = salary_min is not None or salary_max is not None
    if has_salary and not salary_currency:
        raise ValueError("Salary currency is required when a salary range is provided")
    if not has_salary and salary_currency is not None:
        raise ValueError(
            "Provide a minimum or maximum salary when specifying a salary currency"
        )


class JobRequisitionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=160)
    department: Optional[str] = Field(None, max_length=100)
    description: str = Field(..., min_length=20, max_length=10000)
    skills: list[str] = Field(default_factory=list)
    headcount: int = Field(default=1, ge=1, le=500)
    location: str = Field(..., min_length=2, max_length=160)
    employment_type: EmploymentTypeLiteral = "full_time"
    experience_level: ExperienceLevelLiteral = "mid"
    experience_min_years: Optional[int] = Field(None, ge=0, le=60)
    experience_max_years: Optional[int] = Field(None, ge=0, le=60)
    salary_min: Optional[int] = Field(None, ge=0, le=100_000_000)
    salary_max: Optional[int] = Field(None, ge=0, le=100_000_000)
    salary_currency: Optional[str] = Field(None, max_length=3)

    @field_validator("title", "description", "location", mode="before")
    @classmethod
    def strip_req(cls, value: Any) -> Any:
        return _strip_required(value)

    @field_validator("department", mode="before")
    @classmethod
    def strip_opt(cls, value: Any) -> Any:
        return _strip_optional(value)

    @field_validator("skills", mode="before")
    @classmethod
    def validate_skills(cls, value: Any) -> list[str]:
        return _normalize_skills(value)

    @field_validator("salary_currency", mode="before")
    @classmethod
    def validate_currency(cls, value: Any) -> Any:
        return _normalize_currency(value)

    @model_validator(mode="after")
    def validate_ranges(self) -> "JobRequisitionCreate":
        _validate_bounds(
            self.experience_min_years,
            self.experience_max_years,
            self.salary_min,
            self.salary_max,
            self.salary_currency,
        )
        return self


class JobRequisitionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(..., ge=1)
    title: Optional[str] = Field(None, min_length=3, max_length=160)
    department: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, min_length=20, max_length=10000)
    skills: Optional[list[str]] = None
    headcount: Optional[int] = Field(None, ge=1, le=500)
    location: Optional[str] = Field(None, min_length=2, max_length=160)
    employment_type: Optional[EmploymentTypeLiteral] = None
    experience_level: Optional[ExperienceLevelLiteral] = None
    experience_min_years: Optional[int] = Field(None, ge=0, le=60)
    experience_max_years: Optional[int] = Field(None, ge=0, le=60)
    salary_min: Optional[int] = Field(None, ge=0, le=100_000_000)
    salary_max: Optional[int] = Field(None, ge=0, le=100_000_000)
    salary_currency: Optional[str] = Field(None, max_length=3)

    @field_validator(
        "expected_revision",
        "title",
        "description",
        "location",
        "skills",
        "headcount",
        "employment_type",
        "experience_level",
        mode="before",
    )
    @classmethod
    def reject_null_required(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("This field cannot be null")
        return value

    @field_validator("title", "description", "location", mode="before")
    @classmethod
    def strip_req(cls, value: Any) -> Any:
        return _strip_required(value)

    @field_validator("department", mode="before")
    @classmethod
    def strip_opt(cls, value: Any) -> Any:
        return _strip_optional(value)

    @field_validator("skills", mode="before")
    @classmethod
    def validate_skills(cls, value: Any) -> list[str]:
        return _normalize_skills(value)

    @field_validator("salary_currency", mode="before")
    @classmethod
    def validate_currency(cls, value: Any) -> Any:
        return _normalize_currency(value)


class JobTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(..., ge=1)


class JobReviewNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(..., ge=1)
    note: Optional[str] = Field(None, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def strip_opt(cls, value: Any) -> Any:
        return _strip_optional(value)


class JobRequestChangesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(..., ge=1)
    note: str = Field(..., min_length=3, max_length=1000)

    @field_validator("note", mode="before")
    @classmethod
    def strip_req(cls, value: Any) -> Any:
        return _strip_required(value)


class JobRequisitionResponse(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_slug: str
    slug: str
    title: str
    department: Optional[str] = None
    description: str
    skills: list[str]
    headcount: int
    location: str
    employment_type: EmploymentTypeLiteral
    experience_level: ExperienceLevelLiteral
    experience_min_years: Optional[int] = None
    experience_max_years: Optional[int] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    status: JobStatusLiteral
    revision: int
    review_notes: Optional[str] = None
    created_by_user_id: Optional[uuid.UUID] = None
    created_by_name: Optional[str] = None
    submitted_by_name: Optional[str] = None
    reviewed_by_name: Optional[str] = None
    published_by_name: Optional[str] = None
    closed_by_name: Optional[str] = None
    submitted_at: Optional[datetime] = None
    reviewed_at: Optional[datetime] = None
    published_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    public_url: Optional[str] = None


class JobRequisitionListResponse(BaseModel):
    items: list[JobRequisitionResponse]
    total: int
    organization_slug: str
    careers_board_url: str
    status_counts: dict[str, int]
    departments: list[str]


class PublicOrganizationInfo(BaseModel):
    name: str
    slug: str
    industry: Optional[str] = None
    description: Optional[str] = None


class PublicJobResponse(BaseModel):
    slug: str
    title: str
    department: Optional[str] = None
    description: str
    skills: list[str]
    headcount: int
    location: str
    employment_type: EmploymentTypeLiteral
    experience_level: ExperienceLevelLiteral
    experience_min_years: Optional[int] = None
    experience_max_years: Optional[int] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    published_at: Optional[datetime] = None


class PublicCareersBoardResponse(BaseModel):
    organization: PublicOrganizationInfo
    jobs: list[PublicJobResponse]
    total: int
    departments: list[str]
    locations: list[str]
    applications_enabled: bool = False


class PublicJobDetailResponse(BaseModel):
    organization: PublicOrganizationInfo
    job: PublicJobResponse
    applications_enabled: bool = False
