"""One revision-controlled offer per application."""

import sqlalchemy as sa
from app.models.organization import utcnow_naive
from database import Base


class Offer(Base):
    __tablename__ = "job_offers"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["job_applications.organization_id", "job_applications.id"],
            name="fk_offer_application",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "status IN ('review','issued','accepted','declined','returned','withdrawn')",
            name="ck_offer_status",
        ),
        sa.CheckConstraint(
            "revision > 0 AND starts_on > respond_by", name="ck_offer_dates"
        ),
        sa.Index("ix_offer_org_state", "organization_id", "status"),
    )
    application_id = sa.Column(sa.Uuid, primary_key=True)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    author_id = sa.Column(sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL"))
    terms = sa.Column(sa.Text, nullable=False)
    starts_on = sa.Column(sa.Date, nullable=False)
    respond_by = sa.Column(sa.Date, nullable=False)
    status = sa.Column(sa.String(16), nullable=False)
    revision = sa.Column(sa.Integer, nullable=False)
    created_at = sa.Column(sa.DateTime, nullable=False, default=utcnow_naive)
    updated_at = sa.Column(
        sa.DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive
    )
