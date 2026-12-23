import enum
import uuid

from database import Base
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)

from .organization import utcnow_naive


class JobApplicationStatus(str, enum.Enum):
    APPLIED = "applied"
    SCREENING = "screening"
    SHORTLIST_REVIEW = "shortlist_review"


class JobApplication(Base):
    """Consented point-in-time application snapshot scoped to a job requisition.

    Intentionally stores ONLY the limited job-relevant fields the applicant
    explicitly previewed and consented to share — never links directly to the
    private ``candidates`` table so staff queries cannot leak phone numbers,
    bios, resume files/text, external links, AI scores, or mock interviews.
    """

    __tablename__ = "job_applications"
    __table_args__ = (
        Index("uq_job_applications_org_id", "organization_id", "id", unique=True),
        ForeignKeyConstraint(
            ["organization_id", "job_requisition_id"],
            ["job_requisitions.organization_id", "job_requisitions.id"],
            name="fk_job_applications_org_job",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "job_requisition_id",
            "applicant_user_id",
            name="uq_job_applications_job_user",
        ),
        CheckConstraint(
            "status IN ('applied', 'screening', 'shortlist_review')",
            name="ck_job_applications_status",
        ),
        CheckConstraint(
            "experience_years >= 0 AND experience_years <= 100",
            name="ck_job_applications_exp_years",
        ),
        CheckConstraint("revision >= 1", name="ck_job_applications_revision"),
    )

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_requisition_id = Column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )
    applicant_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Explicitly consented limited application snapshot fields.
    applicant_full_name = Column(String(255), nullable=False)
    applicant_email = Column(String(255), nullable=False)
    skills = Column(JSON, nullable=False, default=list)
    experience_years = Column(Integer, nullable=False, default=0)
    education = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    cover_note = Column(Text, nullable=True)

    # Consent audit record.
    consent_given = Column(Boolean, nullable=False, default=True)
    consent_version = Column(String(32), nullable=False, default="v1")
    shared_fields = Column(JSON, nullable=False, default=list)
    consented_at = Column(DateTime, nullable=False, default=utcnow_naive)

    # Human-reviewed pipeline stage (Applied -> Screening -> Shortlist Review).
    status = Column(
        String(32),
        nullable=False,
        default=JobApplicationStatus.APPLIED.value,
        index=True,
    )
    revision = Column(Integer, nullable=False, default=1, server_default="1")
    status_updated_by_user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status_updated_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=utcnow_naive, nullable=False, index=True)
    updated_at = Column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )
