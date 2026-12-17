"""Add optional description to character library entries.

Revision ID: b7e2d49a1c63
Revises: 43146525fa99
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e2d49a1c63"
down_revision: Union[str, Sequence[str], None] = "43146525fa99"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: обновление не меняет существующие записи персонажей.
    with op.batch_alter_table("characters") as batch_op:
        batch_op.add_column(sa.Column("description", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("characters") as batch_op:
        batch_op.drop_column("description")
