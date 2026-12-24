"""add nested task fields and kinds

Revision ID: 0010_add_nested_task_fields_and_kinds
Revises: 0009_training_traces
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_add_nested_task_fields_and_kinds"
down_revision: Union[str, None] = "0009_training_traces"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Task kinds/nested fields
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_tasks_parent_id", "tasks", ["parent_id"], ["id"])
        batch_op.add_column(sa.Column("note", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("kind", sa.Enum("task", "todo", name="taskkind"), nullable=False, server_default="task"))
        batch_op.add_column(sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"))
        batch_op.alter_column("date", existing_type=sa.Date(), nullable=True)
        batch_op.alter_column("start_time", existing_type=sa.Time(), nullable=True)
        batch_op.alter_column("end_time", existing_type=sa.Time(), nullable=True)
    op.create_index("ix_tasks_parent_id", "tasks", ["parent_id"])
    op.create_index("ix_tasks_kind", "tasks", ["kind"])

    # Plan kinds
    with op.batch_alter_table("plans") as batch_op:
        batch_op.add_column(sa.Column("kind", sa.Enum("plan", "schedule", name="plankind"), nullable=False, server_default="plan"))
    op.create_index("ix_plans_kind", "plans", ["kind"])


def downgrade() -> None:
    with op.batch_alter_table("plans") as batch_op:
        batch_op.drop_index("ix_plans_kind")
        batch_op.drop_column("kind")
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_index("ix_tasks_kind")
        batch_op.drop_index("ix_tasks_parent_id")
        batch_op.alter_column("end_time", existing_type=sa.Time(), nullable=False)
        batch_op.alter_column("start_time", existing_type=sa.Time(), nullable=False)
        batch_op.alter_column("date", existing_type=sa.Date(), nullable=False)
        batch_op.drop_column("sort_order")
        batch_op.drop_column("kind")
        batch_op.drop_column("note")
        batch_op.drop_column("parent_id")
