"""Allow Telegram user IDs larger than 32 bits."""

import sqlalchemy as sa

from alembic import op

revision = "005_expand_telegram_user_ids"
down_revision = "004_add_articles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("user_prefs", "user_id", existing_type=sa.Integer(), type_=sa.BigInteger())


def downgrade() -> None:
    op.alter_column("user_prefs", "user_id", existing_type=sa.BigInteger(), type_=sa.Integer())
