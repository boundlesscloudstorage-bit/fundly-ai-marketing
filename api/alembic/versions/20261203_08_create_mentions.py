"""Create mentions and reply opt-out tables.

Revision ID: 20261203_08
Revises: 20261203_07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261203_08"
down_revision: Union[str, None] = "20261203_07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mentions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("brand_id", sa.String(length=80), nullable=False),
        sa.Column("author_id", sa.String(length=32), nullable=False),
        sa.Column("author_username", sa.String(length=40), nullable=False),
        sa.Column("author_name", sa.String(length=100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("draft_reply", sa.Text(), nullable=True),
        sa.Column("reply_external_id", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('new', 'replied', 'skipped', 'failed')", name="ck_mentions_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mentions_brand_id", "mentions", ["brand_id"])
    op.create_index("ix_mentions_author_id", "mentions", ["author_id"])
    op.create_index("ix_mentions_posted_at", "mentions", ["posted_at"])
    op.create_index("ix_mentions_status", "mentions", ["status"])
    op.create_table(
        "reply_optouts",
        sa.Column("author_id", sa.String(length=32), nullable=False),
        sa.Column("author_username", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("author_id"),
    )


def downgrade() -> None:
    op.drop_table("reply_optouts")
    for name in ("ix_mentions_status", "ix_mentions_posted_at", "ix_mentions_author_id", "ix_mentions_brand_id"):
        op.drop_index(name, table_name="mentions")
    op.drop_table("mentions")
