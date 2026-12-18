"""add missing index for plan categories

Revision ID: 0006_plan_category_index
Revises: 0005_plans_hierarchy
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_plan_category_index"
down_revision: Union[str, None] = "0005_plans_hierarchy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_plans_category", "plans", ["category"])


def downgrade() -> None:
    op.drop_index("ix_plans_category", table_name="plans")
