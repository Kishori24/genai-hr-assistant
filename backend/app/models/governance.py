"""Enterprise governance & data retention policy model (Phase 5)."""

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class RetentionPolicy(Base):
    __tablename__ = "org_retention_policies"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_ret_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_ret_user",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "audit_log_days >= 30 AND audit_log_days <= 3650", name="ck_ret_audit_days"
        ),
        sa.CheckConstraint(
            "meeting_transcript_days >= 7 AND meeting_transcript_days <= 3650",
            name="ck_ret_transcript_days",
        ),
        sa.CheckConstraint(
            "grievance_closed_days >= 30 AND grievance_closed_days <= 3650",
            name="ck_ret_grievance_days",
        ),
        sa.CheckConstraint(
            "onboarding_completed_days >= 30 AND onboarding_completed_days <= 3650",
            name="ck_ret_onboarding_days",
        ),
    )

    organization_id = sa.Column(sa.Uuid, primary_key=True)
    audit_log_days = sa.Column(
        sa.Integer, nullable=False, default=365, server_default="365"
    )
    meeting_transcript_days = sa.Column(
        sa.Integer, nullable=False, default=180, server_default="180"
    )
    grievance_closed_days = sa.Column(
        sa.Integer, nullable=False, default=730, server_default="730"
    )
    onboarding_completed_days = sa.Column(
        sa.Integer, nullable=False, default=365, server_default="365"
    )
    updated_by_user_id = sa.Column(sa.Uuid, nullable=True)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
