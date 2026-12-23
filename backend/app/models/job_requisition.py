import enum
import uuid

from database import Base
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)

from .organization import utcnow_naive


class JobRequisitionStatus(str, enum.Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    PUBLISHED = "published"
    CLOSED = "closed"


class EmploymentType(str, enum.Enum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"


class ExperienceLevel(str, enum.Enum):
    ENTRY = "entry"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    EXECUTIVE = "executive"


class JobRequisition(Base):
    __tablename__ = "job_requisitions"
    __table_args__ = (
        Index("uq_job_requisitions_org_id", "organization_id", "id", unique=True),
        UniqueConstraint(
            "organization_id", "slug", name="uq_job_requisitions_org_slug"
        ),
        CheckConstraint(
            "status IN ('draft', 'pending_approval', 'changes_requested', 'approved', 'published', 'closed')",
            name="ck_job_requisitions_status",
        ),
        CheckConstraint(
            "employment_type IN ('full_time', 'part_time', 'contract', 'internship', 'temporary')",
            name="ck_job_requisitions_employment_type",
        ),
        CheckConstraint(
            "experience_level IN ('entry', 'mid', 'senior', 'lead', 'executive')",
            name="ck_job_requisitions_experience_level",
        ),
        CheckConstraint(
            "headcount >= 1 AND headcount <= 500", name="ck_job_requisitions_headcount"
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR (experience_min_years >= 0 AND experience_min_years <= 60)",
            name="ck_job_requisitions_exp_min",
        ),
        CheckConstraint(
            "experience_max_years IS NULL OR (experience_max_years >= 0 AND experience_max_years <= 60)",
            name="ck_job_requisitions_exp_max",
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL OR experience_max_years >= experience_min_years",
            name="ck_job_requisitions_exp_range",
        ),
        CheckConstraint(
            "salary_min IS NULL OR salary_min >= 0",
            name="ck_job_requisitions_salary_min",
        ),
        CheckConstraint(
            "salary_max IS NULL OR salary_max >= 0",
            name="ck_job_requisitions_salary_max",
        ),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_max >= salary_min",
            name="ck_job_requisitions_salary_range",
        ),
        CheckConstraint(
            "(salary_min IS NULL AND salary_max IS NULL AND salary_currency IS NULL) "
            "OR ((salary_min IS NOT NULL OR salary_max IS NOT NULL) AND salary_currency IS NOT NULL)",
            name="ck_job_requisitions_salary_currency_pair",
        ),
        CheckConstraint("revision >= 1", name="ck_job_requisitions_revision"),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug = Column(String(100), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    department = Column(String(100), nullable=True)
    description = Column(Text, nullable=False)
    skills = Column(JSON, nullable=False, default=list)
    headcount = Column(Integer, nullable=False, default=1)
    location = Column(String(160), nullable=False)
    employment_type = Column(
        String(32), nullable=False, default=EmploymentType.FULL_TIME.value
    )
    experience_level = Column(
        String(32), nullable=False, default=ExperienceLevel.MID.value
    )
    experience_min_years = Column(Integer, nullable=True)
    experience_max_years = Column(Integer, nullable=True)
    salary_min = Column(Integer, nullable=True)
    salary_max = Column(Integer, nullable=True)
    salary_currency = Column(String(3), nullable=True)
    status = Column(
        String(32), nullable=False, default=JobRequisitionStatus.DRAFT.value, index=True
    )
    revision = Column(Integer, nullable=False, default=1, server_default="1")
    review_notes = Column(Text, nullable=True)

    created_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    updated_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    submitted_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    published_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    closed_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    submitted_at = Column(DateTime, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    published_at = Column(DateTime, nullable=True, index=True)
    closed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive, nullable=False)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )
