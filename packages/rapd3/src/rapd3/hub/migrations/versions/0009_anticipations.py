"""Datasets a sender says are coming

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "anticipations",
        sa.Column("id", sa.String(length=24), nullable=False),
        sa.Column("received", sa.String(length=32), nullable=False),
        sa.Column("expires", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=200), nullable=True),
        sa.Column("source_dataset_id", sa.String(length=200), nullable=True),
        sa.Column("sender_ref", sa.String(length=200), nullable=True),
        sa.Column("storage", sa.String(length=100), nullable=True),
        sa.Column("key", sa.String(length=1000), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=True),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("anticipations")
