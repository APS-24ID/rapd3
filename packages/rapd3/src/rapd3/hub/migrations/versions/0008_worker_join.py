"""A one-time token by which a worker on another machine joins

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workers", schema=None) as batch_op:
        batch_op.add_column(sa.Column("join_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("join_expires", sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("workers", schema=None) as batch_op:
        batch_op.drop_column("join_expires")
        batch_op.drop_column("join_hash")
