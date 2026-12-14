"""A project file kept for another, such as a model's reference free set

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-14
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("project_files", schema=None) as batch_op:
        batch_op.add_column(sa.Column("goes_with", sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("project_files", schema=None) as batch_op:
        batch_op.drop_column("goes_with")
