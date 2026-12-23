"""Organization-specific HR professional profiles."""

import sqlalchemy as sa
from alembic import op

revision = "bc25b6c7d8e9"
down_revision = "ab14a5b6c7d8"
branch_labels = depends_on = None
depends_on = None


def upgrade():
    op.add_column(
        "organization_memberships", sa.Column("hr_profile", sa.JSON(), nullable=True)
    )


def downgrade():
    op.drop_column("organization_memberships", "hr_profile")
