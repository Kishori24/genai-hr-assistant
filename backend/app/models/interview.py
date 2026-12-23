import enum
import uuid
from datetime import datetime

from database import Base
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import relationship


class InterviewStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Interview(Base):
    __tablename__ = "interviews"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_id = Column(
        Uuid(as_uuid=True), ForeignKey("candidates.id"), nullable=False, index=True
    )
    job_title = Column(String(255), nullable=False)
    job_description = Column(Text, nullable=True)
    interview_type = Column(
        String(50), default="technical", nullable=False
    )  # technical, behavioral, general
    questions = Column(JSON, default=list, nullable=False)  # List of questions
    answers = Column(JSON, default=list, nullable=False)  # List of answers
    scores = Column(JSON, default=dict, nullable=False)  # Detailed scoring
    overall_score = Column(Float, default=0.0, nullable=False)
    feedback = Column(Text, nullable=True)
    status = Column(
        Enum(InterviewStatus), default=InterviewStatus.SCHEDULED, nullable=False
    )
    duration_minutes = Column(Integer, default=0, nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    candidate = relationship("Candidate", back_populates="interviews")

    def __repr__(self):
        return (
            f"<Interview(id={self.id}, candidate_id={self.candidate_id}, status={self.status})>",
        )
