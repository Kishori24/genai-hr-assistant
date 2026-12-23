import uuid
from datetime import datetime

from database import Base
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import relationship


class Candidate(Base):
    __tablename__ = "candidates"

    id = Column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        Uuid(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
        unique=True,
    )
    resume_path = Column(String(500), nullable=True)
    resume_text = Column(Text, nullable=True)
    skills = Column(JSON, default=list, nullable=False)
    experience_years = Column(Integer, default=0, nullable=False)
    education = Column(String(255), nullable=True)
    phone_number = Column(String(20), nullable=True)
    location = Column(String(255), nullable=True)
    bio = Column(Text, nullable=True)
    github_url = Column(String(500), nullable=True)
    linkedin_url = Column(String(500), nullable=True)
    portfolio_url = Column(String(500), nullable=True)
    overall_score = Column(Float, default=0.0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    user = relationship("User")
    interviews = relationship(
        "Interview", back_populates="candidate", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Candidate(id={{self.id}}, user_id={{self.user_id}}, experience={{self.experience_years}}yr)>"
