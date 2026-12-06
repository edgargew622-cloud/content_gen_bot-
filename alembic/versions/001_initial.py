"""Initial migration — creates all tables and indexes as they exist in production.

Revision ID: 001_initial
Revises: None
Create Date: 2026-06-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── posts ──────────────────────────────────────────────────────────────
    op.create_table(
        "posts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("published_at", sa.Text(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("tokens_used", sa.Integer(), server_default="0"),
        sa.Column("provider", sa.Text(), server_default=""),
        sa.Column("reaction_score", sa.Integer(), server_default="0"),
        sa.Column("channel_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("format", sa.Text(), nullable=False, server_default=""),
        sa.Column("post_hour", sa.Integer(), nullable=False, server_default="-1"),
    )
    op.create_index("idx_posts_hash", "posts", ["text_hash"])
    op.create_index("idx_posts_topic", "posts", ["topic"])
    op.create_index("idx_posts_published", "posts", ["published_at"])
    op.create_index("idx_posts_message_id", "posts", ["message_id"])
    op.create_index("idx_posts_channel", "posts", ["channel_id"])
    op.create_index("idx_posts_format", "posts", ["format"])

    # ── kv ─────────────────────────────────────────────────────────────────
    op.create_table(
        "kv",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
    )

    # ── user_prefs ─────────────────────────────────────────────────────────
    op.create_table(
        "user_prefs",
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
    )

    # ── scheduled_posts ────────────────────────────────────────────────────
    op.create_table(
        "scheduled_posts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("topic", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("image_blob", sa.LargeBinary(), nullable=True),
        sa.Column("run_at", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("channel_id", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("idx_sched_run_at", "scheduled_posts", ["run_at", "status"])


def downgrade() -> None:
    op.drop_index("idx_sched_run_at", table_name="scheduled_posts")
    op.drop_table("scheduled_posts")
    op.drop_table("user_prefs")
    op.drop_table("kv")
    op.drop_index("idx_posts_format", table_name="posts")
    op.drop_index("idx_posts_channel", table_name="posts")
    op.drop_index("idx_posts_message_id", table_name="posts")
    op.drop_index("idx_posts_published", table_name="posts")
    op.drop_index("idx_posts_topic", table_name="posts")
    op.drop_index("idx_posts_hash", table_name="posts")
    op.drop_table("posts")
