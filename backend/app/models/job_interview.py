"""Organization interviews are independent of personal interview practice."""

import uuid

from database import Base
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)

from .organization import utcnow_naive

MAX_DURATION_MINUTES = 180


class JobInterview(Base):
    __tablename__ = "job_interviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["job_applications.organization_id", "job_applications.id"],
            name="fk_job_interviews_org_application",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "interviewer_user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_job_interviews_org_interviewer",
        ),
        UniqueConstraint("organization_id", "id", name="uq_job_interviews_org_id"),
        Index(
            "uq_job_interviews_active",
            "application_id",
            unique=True,
            sqlite_where=text("status = 'scheduled'"),
            postgresql_where=text("status = 'scheduled'"),
        ),
        Index("ix_job_interviews_application", "application_id", "created_at"),
        Index("ix_job_interviews_schedule", "status", "starts_at"),
        Index("ix_job_interviews_interviewer", "interviewer_user_id"),
        CheckConstraint(
            "status IN ('scheduled', 'cancelled', 'completed')",
            name="ck_job_interviews_status",
        ),
        CheckConstraint(
            "status <> 'scheduled' OR interviewer_user_id IS NOT NULL",
            name="ck_job_interviews_assigned",
        ),
        CheckConstraint(
            "duration_minutes BETWEEN 15 AND 180", name="ck_job_interviews_duration"
        ),
        CheckConstraint("revision >= 1", name="ck_job_interviews_revision"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id = Column(Uuid, nullable=False)
    application_id = Column(Uuid, nullable=False)
    interviewer_user_id = Column(Uuid, nullable=True)
    starts_at = Column(DateTime, nullable=False)  # UTC, like all persisted timestamps
    duration_minutes = Column(Integer, nullable=False)
    meeting_details = Column(String(500), nullable=False)
    status = Column(String(16), nullable=False, default="scheduled")
    revision = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
    updated_at = Column(
        DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )


class InterviewScorecard(Base):
    """One final submission per interview. Author is the locked-in interviewer."""

    __tablename__ = "interview_scorecards"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["job_interviews.organization_id", "job_interviews.id"],
            name="fk_scorecards_org_interview",
            ondelete="CASCADE",
        ),
        CheckConstraint("role_skills BETWEEN 1 AND 5", name="ck_scorecards_skills"),
        CheckConstraint(
            "problem_solving BETWEEN 1 AND 5", name="ck_scorecards_solving"
        ),
        CheckConstraint(
            "communication BETWEEN 1 AND 5", name="ck_scorecards_communication"
        ),
    )

    interview_id = Column(Uuid, primary_key=True)
    organization_id = Column(Uuid, nullable=False)
    role_skills = Column(Integer, nullable=False)
    role_skills_evidence = Column(String(1500), nullable=False)
    problem_solving = Column(Integer, nullable=False)
    problem_solving_evidence = Column(String(1500), nullable=False)
    communication = Column(Integer, nullable=False)
    communication_evidence = Column(String(1500), nullable=False)
    submitted_at = Column(DateTime, nullable=False, default=utcnow_naive)
