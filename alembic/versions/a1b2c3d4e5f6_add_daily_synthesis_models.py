"""add daily synthesis models

Revision ID: a1b2c3d4e5f6
Revises: cd9c6733b3c4
Create Date: 2026-04-15 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "cd9c6733b3c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "daily_summary_run",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("run_timestamp", sa.DateTime(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("adapters_used", sa.JSON(), nullable=True),
        sa.Column("adapters_failed", sa.JSON(), nullable=True),
        sa.Column("artifact_paths", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("target_date"),
    )
    op.create_index(
        "ix_daily_summary_run_status", "daily_summary_run", ["status"], unique=False
    )

    op.create_table(
        "normalized_activity",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("source_adapter", sa.String(length=64), nullable=False),
        sa.Column("activity_type", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False),
        sa.Column("topic", sa.String(length=256), nullable=False),
        sa.Column("project", sa.String(length=256), nullable=False),
        sa.Column("dedup_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["daily_summary_run.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedup_hash"),
    )
    op.create_index(
        "ix_normalized_activity_run_id",
        "normalized_activity",
        ["run_id"],
        unique=False,
    )
    op.create_index(
        "ix_normalized_activity_type",
        "normalized_activity",
        ["activity_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_normalized_activity_type", table_name="normalized_activity")
    op.drop_index("ix_normalized_activity_run_id", table_name="normalized_activity")
    op.drop_table("normalized_activity")
    op.drop_index("ix_daily_summary_run_status", table_name="daily_summary_run")
    op.drop_table("daily_summary_run")
