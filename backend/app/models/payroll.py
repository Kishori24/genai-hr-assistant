from uuid import uuid4

import sqlalchemy as sa
from database import Base


class PayStatement(Base):
    __tablename__ = "pay_statements"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id", "employee_id", "period", name="uq_pay_period"
        ),
    )
    id = sa.Column(sa.Uuid, primary_key=True, default=uuid4)
    organization_id = sa.Column(sa.Uuid, nullable=False)
    employee_id = sa.Column(sa.Uuid, nullable=False)
    recipient_id = sa.Column(sa.Uuid, nullable=False)
    author_id = sa.Column(sa.Uuid, nullable=False)
    period = sa.Column(sa.String(7), nullable=False)
    currency = sa.Column(sa.String(3), nullable=False)
    status = sa.Column(sa.String(16), nullable=False)
    revision = sa.Column(sa.Integer, nullable=False)
    history = sa.Column(sa.JSON, nullable=False)
