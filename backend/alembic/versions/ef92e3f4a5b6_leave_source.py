"""Link configured allowances to an immutable tenant policy version."""

import sqlalchemy as sa
from alembic import op

revision = "ef92e3f4a5b6"
down_revision = "de81d2e3f4a5"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "leave_policies", sa.Column("source_version", sa.Integer(), nullable=True)
    )


def downgrade():
    op.drop_column("leave_policies", "source_version")
