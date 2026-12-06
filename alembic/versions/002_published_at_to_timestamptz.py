"""Migrate published_at, run_at, created_at from TEXT to TIMESTAMPTZ.

Revision ID: 002_published_at_to_timestamptz
Revises: 001_initial
Create Date: 2026-07-06
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers
revision: str = "002_published_at_to_timestamptz"
down_revision: str | None = "001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Convert TEXT date columns to TIMESTAMPTZ."""
    # posts.published_at
    op.execute(
        "ALTER TABLE posts "
        "ALTER COLUMN published_at TYPE TIMESTAMPTZ USING published_at::timestamptz"
    )
    # Recreate index on the new column type
    op.drop_index("idx_posts_published", table_name="posts")
    op.create_index("idx_posts_published", "posts", ["published_at"])

    # scheduled_posts.run_at
    op.execute(
        "ALTER TABLE scheduled_posts ALTER COLUMN run_at TYPE TIMESTAMPTZ USING run_at::timestamptz"
    )
    # scheduled_posts.created_at
    op.execute(
        "ALTER TABLE scheduled_posts "
        "ALTER COLUMN created_at TYPE TIMESTAMPTZ USING created_at::timestamptz"
    )
    # Recreate index on run_at
    op.drop_index("idx_sched_run_at", table_name="scheduled_posts")
    op.create_index("idx_sched_run_at", "scheduled_posts", ["run_at", "status"])


def downgrade() -> None:
    """Convert TIMESTAMPTZ columns back to TEXT."""
    # Recreate index as TEXT first
    op.drop_index("idx_posts_published", table_name="posts")
    op.execute(
        "ALTER TABLE posts "
        "ALTER COLUMN published_at TYPE TEXT "
        "USING to_char(published_at AT TIME ZONE 'UTC', "
        '\'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"\')'
    )
    op.create_index("idx_posts_published", "posts", ["published_at"])

    op.drop_index("idx_sched_run_at", table_name="scheduled_posts")
    op.execute(
        "ALTER TABLE scheduled_posts "
        "ALTER COLUMN run_at TYPE TEXT "
        "USING to_char(run_at AT TIME ZONE 'UTC', "
        '\'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"\')'
    )
    op.execute(
        "ALTER TABLE scheduled_posts "
        "ALTER COLUMN created_at TYPE TEXT "
        "USING to_char(created_at AT TIME ZONE 'UTC', "
        '\'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"\')'
    )
    op.create_index("idx_sched_run_at", "scheduled_posts", ["run_at", "status"])
