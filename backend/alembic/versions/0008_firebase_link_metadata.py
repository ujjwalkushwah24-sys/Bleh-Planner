"""record Firebase identity-link time

Revision ID: 0008_firebase_link_metadata
Revises: 0007_firebase_identity
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_firebase_link_metadata"
down_revision: Union[str, None] = "0007_firebase_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("firebase_linked_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "firebase_linked_at")
