import sqlalchemy as sa
from database import Base

from .organization import utcnow_naive


class ReportingLine(Base):
    __tablename__ = "reporting_lines"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "employee_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
            name="fk_reporting_employee",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "manager_id"],
            ["employees.organization_id", "employees.id"],
            ondelete="CASCADE",
            name="fk_reporting_manager",
        ),
        sa.CheckConstraint("employee_id <> manager_id", name="ck_distinct_manager"),
        sa.Index("ix_manager_team", "organization_id", "manager_id"),
    )
    organization_id = sa.Column(sa.Uuid, primary_key=True)
    employee_id = sa.Column(sa.Uuid, primary_key=True)
    manager_id = sa.Column(sa.Uuid, nullable=False)
    updated_at = sa.Column(
        sa.DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False
    )


def clear_reporting(db, org_id, employee_id):
    db.query(ReportingLine).filter(
        ReportingLine.organization_id == org_id,
        (ReportingLine.employee_id == employee_id)
        | (ReportingLine.manager_id == employee_id),
    ).delete(synchronize_session=False)
