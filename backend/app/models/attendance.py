import uuid

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class TimeEntry(Base):
    __tablename__ = "time_entries"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            ondelete="CASCADE",
            name="fk_time_member",
        ),
        sa.CheckConstraint(
            "status IN ('open','draft','pending','approved','returned','void')",
            name="ck_time_status",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at", name="ck_time_range"
        ),
        sa.CheckConstraint(
            "status = 'void' OR (status = 'open') = (ended_at IS NULL)",
            name="ck_time_open",
        ),
        sa.Index(
            "uq_time_open",
            "organization_id",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'open'"),
            sqlite_where=sa.text("status = 'open'"),
        ),
        sa.Index("ix_time_history", "organization_id", "user_id", "started_at"),
        sa.Index("ix_time_queue", "organization_id", "status", "started_at"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid.uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    user_id = sa.Column(sa.Uuid, nullable=False)
    started_at = sa.Column(sa.DateTime, nullable=False)
    ended_at = sa.Column(sa.DateTime)
    proposed_start = sa.Column(sa.DateTime)
    proposed_end = sa.Column(sa.DateTime)
    correction = sa.Column(sa.String(500))
    review_note = sa.Column(sa.String(500))
    status = sa.Column(sa.String(12), nullable=False)
    revision = sa.Column(sa.Integer, nullable=False, default=1)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
