"""Add durable idempotency claims for Telegram publications.

Revision ID: 003_add_publication_claims
Revises: 002_published_at_to_timestamptz
Create Date: 2026-07-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "003_add_publication_claims"
down_revision: str | None = "002_published_at_to_timestamptz"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "publication_claims",
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("channel_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="publishing"),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.PrimaryKeyConstraint("text_hash", "channel_id"),
    )


def downgrade() -> None:
    op.drop_table("publication_claims")
