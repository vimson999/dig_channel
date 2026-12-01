"""Persist Bilibili limited-free windows on upload tasks."""

from alembic import op
import sqlalchemy as sa


revision = "20261201_bilibili_limited_free"
down_revision = "20261112_upower_topics"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "publication_task_bilibili_uploads",
        sa.Column("limited_free_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "publication_task_bilibili_uploads",
        sa.Column("limited_free_start_time", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "publication_task_bilibili_uploads",
        sa.Column("limited_free_end_time", sa.BigInteger(), nullable=True),
    )


def downgrade():
    op.drop_column("publication_task_bilibili_uploads", "limited_free_end_time")
    op.drop_column("publication_task_bilibili_uploads", "limited_free_start_time")
    op.drop_column("publication_task_bilibili_uploads", "limited_free_enabled")
