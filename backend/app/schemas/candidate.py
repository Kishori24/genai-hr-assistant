import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class CandidateBase(BaseModel):
    skills: List[str] = Field(default_factory=list, max_length=50)
    experience_years: int = Field(default=0, ge=0, le=100)
    education: Optional[str] = Field(None, max_length=255)
    phone_number: Optional[str] = Field(None, max_length=20)
    location: Optional[str] = Field(None, max_length=255)
    bio: Optional[str] = Field(None, max_length=1000)


class CandidateCreate(CandidateBase):
    github_url: Optional[HttpUrl] = None
    linkedin_url: Optional[HttpUrl] = None
    portfolio_url: Optional[HttpUrl] = None


class CandidateUpdate(BaseModel):
    skills: Optional[List[str]] = Field(None, max_length=50)
    experience_years: Optional[int] = Field(None, ge=0, le=100)
    education: Optional[str] = Field(None, max_length=255)
    phone_number: Optional[str] = Field(None, max_length=20)
    location: Optional[str] = Field(None, max_length=255)
    bio: Optional[str] = Field(None, max_length=1000)
    github_url: Optional[HttpUrl] = None
    linkedin_url: Optional[HttpUrl] = None
    portfolio_url: Optional[HttpUrl] = None

    @field_validator("skills", "experience_years", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class CandidateResponse(CandidateBase):
    id: uuid.UUID
    user_id: uuid.UUID
    resume_path: Optional[str]
    overall_score: float
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CandidateDetailResponse(CandidateResponse):
    github_url: Optional[str]
    linkedin_url: Optional[str]
    portfolio_url: Optional[str]
