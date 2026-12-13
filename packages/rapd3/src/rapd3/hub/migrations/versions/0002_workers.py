"""Workers

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workers",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("added", sa.String(length=32), nullable=False),
        sa.Column("removed", sa.String(length=32), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("ready", sa.JSON(), nullable=True),
        sa.Column("ready_at", sa.String(length=32), nullable=True),
        sa.Column("idle_since", sa.String(length=32), nullable=True),
        sa.Column("job_id", sa.String(length=24), nullable=True),
        sa.PrimaryKeyConstraint("name"),
    )


def downgrade() -> None:
    op.drop_table("workers")
