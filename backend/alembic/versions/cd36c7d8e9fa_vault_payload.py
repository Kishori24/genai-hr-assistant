"""Transactional document storage for deployments without a persistent disk."""

import sqlalchemy as sa
from alembic import op

revision = "cd36c7d8e9fa"
down_revision = "bc25b6c7d8e9"
branch_labels = depends_on = None
depends_on = None


def upgrade():
    op.add_column("hr_documents", sa.Column("payload", sa.LargeBinary, nullable=True))


def downgrade():
    if (
        op.get_bind()
        .execute(
            sa.text("SELECT 1 FROM hr_documents WHERE payload IS NOT NULL LIMIT 1")
        )
        .first()
    ):
        raise RuntimeError(
            "Export database-backed documents before removing their storage column."
        )
    op.drop_column("hr_documents", "payload")
