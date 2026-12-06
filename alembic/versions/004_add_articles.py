"""Add articles table for the Telegraph blog.

Revision ID: 004_add_articles
Revises: 003_add_publication_claims
Create Date: 2026-10-05
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "004_add_articles"
down_revision: str | None = "003_add_publication_claims"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "articles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("teaser", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("telegraph_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("telegraph_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("channel_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=False, server_default=""),
        sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_articles_status", "articles", ["status"])


def downgrade() -> None:
    op.drop_index("idx_articles_status", table_name="articles")
    op.drop_table("articles")
