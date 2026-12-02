"""Create X connection and OAuth state tables.

Revision ID: 20261202_06
Revises: 20261202_05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261202_06"
down_revision: Union[str, None] = "20261202_05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "x_connections",
        sa.Column("brand_id", sa.String(length=80), nullable=False),
        sa.Column("x_user_id", sa.String(length=40), nullable=False),
        sa.Column("x_username", sa.String(length=40), nullable=False),
        sa.Column("access_token_enc", sa.Text(), nullable=False),
        sa.Column("refresh_token_enc", sa.Text(), nullable=True),
        sa.Column("scope", sa.String(length=300), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("needs_reconnect", sa.Boolean(), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("brand_id"),
    )
    op.create_table(
        "x_oauth_states",
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("brand_id", sa.String(length=80), nullable=False),
        sa.Column("code_verifier", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("state"),
    )
    op.create_index("ix_x_oauth_states_created_at", "x_oauth_states", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_x_oauth_states_created_at", table_name="x_oauth_states")
    op.drop_table("x_oauth_states")
    op.drop_table("x_connections")
