from uuid import uuid4

import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class PolicyArticle(Base):
    __tablename__ = "policy_articles"
    __table_args__ = (
        sa.UniqueConstraint(
            "organization_id", "slug", "version", name="uq_policy_version"
        ),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(
        sa.Uuid, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    effective_on = sa.Column(sa.Date)
    expires_on = sa.Column(sa.Date)
    slug = sa.Column(sa.String(160), nullable=False)
    title = sa.Column(sa.String(120), nullable=False)
    version = sa.Column(sa.Integer, nullable=False)
    content = sa.Column(sa.Text, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)


class HelpRequest(Base):
    __tablename__ = "help_requests"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            [
                "organization_memberships.organization_id",
                "organization_memberships.user_id",
            ],
            name="fk_help_member",
            ondelete="CASCADE",
        ),
        sa.Index("ix_help_member", "organization_id", "user_id", "created_at"),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    user_id = sa.Column(sa.Uuid, nullable=False)
    question = sa.Column(sa.Text, nullable=False)
    answer = sa.Column(sa.Text)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    answered_at = sa.Column(sa.DateTime)


class PolicyProposal(Base):
    __tablename__ = "policy_proposals"
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(
        sa.Uuid,
        sa.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = sa.Column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    payload = sa.Column(sa.JSON, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
