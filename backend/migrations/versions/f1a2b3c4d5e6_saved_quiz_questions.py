"""add explicit saved state for review questions

Revision ID: f1a2b3c4d5e6
Revises: e4bb24eb3264
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "e4bb24eb3264"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("quiz_items", schema=None) as batch_op:
        batch_op.add_column(sa.Column("saved", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.create_index(batch_op.f("ix_quiz_items_saved"), ["saved"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("quiz_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_quiz_items_saved"))
        batch_op.drop_column("saved")
