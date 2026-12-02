"""Create the publish audit log and app settings tables.

Revision ID: 20261202_05
Revises: 20261120_04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261202_05"
down_revision: Union[str, None] = "20261120_04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value", sa.String(length=200), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "publish_log",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("calendar_entry_id", sa.String(length=36), nullable=False),
        sa.Column("draft_id", sa.String(length=36), nullable=True),
        sa.Column("brand_id", sa.String(length=80), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("external_id", sa.String(length=80), nullable=True),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('dry_run', 'published', 'failed', 'blocked')", name="ck_publish_log_status"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_publish_log_calendar_entry_id", "publish_log", ["calendar_entry_id"])
    op.create_index("ix_publish_log_brand_id", "publish_log", ["brand_id"])
    op.create_index("ix_publish_log_created_at", "publish_log", ["created_at"])
    op.create_index(
        "uq_publish_log_entry_published",
        "publish_log",
        ["calendar_entry_id"],
        unique=True,
        sqlite_where=sa.text("status = 'published'"),
        postgresql_where=sa.text("status = 'published'"),
    )


def downgrade() -> None:
    op.drop_index("uq_publish_log_entry_published", table_name="publish_log")
    op.drop_index("ix_publish_log_created_at", table_name="publish_log")
    op.drop_index("ix_publish_log_brand_id", table_name="publish_log")
    op.drop_index("ix_publish_log_calendar_entry_id", table_name="publish_log")
    op.drop_table("publish_log")
    op.drop_table("app_settings")
