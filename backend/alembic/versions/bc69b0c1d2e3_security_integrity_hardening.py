"""Corrective migration: fix composite FK SET NULL on meeting actions and transcript consent default."""

import sqlalchemy as sa
from alembic import op

revision = "bc69b0c1d2e3"
down_revision = "ab58a9b0c1d2"
branch_labels = depends_on = None


def upgrade():
    with op.batch_alter_table("hr_meeting_transcripts") as batch:
        batch.alter_column(
            "consent_confirmed",
            existing_type=sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        )
    with op.batch_alter_table("hr_meeting_action_items") as batch:
        batch.drop_constraint("fk_hr_meeting_actions_assignee", type_="foreignkey")
        batch.create_foreign_key(
            "fk_hr_meeting_actions_assignee",
            "employees",
            ["organization_id", "assignee_employee_id"],
            ["organization_id", "id"],
            ondelete="RESTRICT",
        )


def downgrade():
    with op.batch_alter_table("hr_meeting_action_items") as batch:
        batch.drop_constraint("fk_hr_meeting_actions_assignee", type_="foreignkey")
        batch.create_foreign_key(
            "fk_hr_meeting_actions_assignee",
            "employees",
            ["organization_id", "assignee_employee_id"],
            ["organization_id", "id"],
            ondelete="SET NULL",
        )
    with op.batch_alter_table("hr_meeting_transcripts") as batch:
        batch.alter_column(
            "consent_confirmed",
            existing_type=sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        )
