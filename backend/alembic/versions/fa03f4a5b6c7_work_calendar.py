"""Organization operating preferences and annual leave calendar snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "fa03f4a5b6c7"
down_revision = "ef92e3f4a5b6"
branch_labels = depends_on = None


def upgrade():
    op.add_column("organizations", sa.Column("operating_settings", sa.JSON()))
    op.add_column("leave_policies", sa.Column("working_days", sa.JSON()))


def downgrade():
    op.drop_column("leave_policies", "working_days")
    op.drop_column("organizations", "operating_settings")
