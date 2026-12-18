"""add nullable Firebase identity mapping to users

Revision ID: 0007_firebase_identity
Revises: 0006_plan_category_index
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_firebase_identity"
down_revision: Union[str, None] = "0006_plan_category_index"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("firebase_uid", sa.String(length=128), nullable=True))
    op.create_index("ix_users_firebase_uid", "users", ["firebase_uid"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_firebase_uid", table_name="users")
    op.drop_column("users", "firebase_uid")
