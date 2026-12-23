from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from app.models.job_interview import MAX_DURATION_MINUTES
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class InterviewChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(strict=True, ge=1)


class InterviewSchedule(InterviewChange):
    interviewer_user_id: UUID
    starts_at: AwareDatetime
    duration_minutes: int = Field(strict=True, ge=15, le=MAX_DURATION_MINUTES)
    meeting_details: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")

    @field_validator("starts_at", mode="before")
    @classmethod
    def require_timestamp(cls, value):
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("Use an ISO date and time including a UTC offset.")
        return value

    @field_validator("starts_at")
    @classmethod
    def to_utc(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(timezone.utc)
        except OverflowError as exc:
            raise ValueError("Date outside supported range.") from exc


Rating = Annotated[int, Field(strict=True, ge=1, le=5)]
Evidence = Annotated[str, Field(min_length=1, max_length=1500, pattern=r"^[^\x00]+$")]


class Scorecard(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, from_attributes=True
    )
    role_skills: Rating
    role_skills_evidence: Evidence
    problem_solving: Rating
    problem_solving_evidence: Evidence
    communication: Rating
    communication_evidence: Evidence


class InterviewCompletion(InterviewChange):
    scorecard: Scorecard


class CandidateInterview(BaseModel):
    status: Literal["scheduled", "cancelled", "completed"]
    starts_at: AwareDatetime
    duration_minutes: int
    meeting_details: str


class StaffInterview(CandidateInterview):
    id: UUID
    revision: int
    interviewer_user_id: UUID | None
    interviewer_name: str | None
    scorecard: Scorecard | None


class InterviewerOption(BaseModel):
    user_id: UUID
    full_name: str
    role: str


class InterviewPanel(BaseModel):
    application_revision: int
    interviewers: list[InterviewerOption]
    items: list[StaffInterview]
