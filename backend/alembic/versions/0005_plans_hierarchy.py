"""recursive plans + notes, per-item alert config with inheritance

- New tables: plans (self-referential tree), notes.
- tasks.plan_id (nullable, existing rows untouched -> standalone tasks).
- tasks notification_minutes_before / notification_ringtone (nullable).
- messages.plan_id (nullable) for recoverable per-plan conversations.
- Existing task alert columns become nullable *overrides* (NULL = inherit).
  Their stored values already equal today's effective values, so behaviour
  is unchanged; only the constraint relaxes. SQLite needs batch mode for
  column-alter and constraint operations (copy-and-move).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_plans_hierarchy"
down_revision: Union[str, None] = "0004_hallucination_guards"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column("alarm_enabled", existing_type=sa.Boolean(), nullable=True)
        batch_op.alter_column("alarm_minutes_before", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("alarm_ringtone", existing_type=sa.String(255), nullable=True)
        batch_op.alter_column("notification_enabled", existing_type=sa.Boolean(), nullable=True)
        batch_op.add_column(sa.Column("plan_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("notification_minutes_before", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("notification_ringtone", sa.String(255), nullable=True))
    op.create_index("ix_tasks_plan_id", "tasks", ["plan_id"])

    op.create_table(
        "plans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("objective", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.Enum("study", "workout", "diet", "work", "personal", "other", name="category"), nullable=False, server_default="other"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scheduled_date", sa.Date(), nullable=True),
        sa.Column("start_time", sa.Time(), nullable=True),
        sa.Column("notification_enabled", sa.Boolean(), nullable=True),
        sa.Column("notification_minutes_before", sa.Integer(), nullable=True),
        sa.Column("notification_ringtone", sa.String(255), nullable=True),
        sa.Column("alarm_enabled", sa.Boolean(), nullable=True),
        sa.Column("alarm_minutes_before", sa.Integer(), nullable=True),
        sa.Column("alarm_ringtone", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["plans.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plans_user_id", "plans", ["user_id"])
    op.create_index("ix_plans_parent_id", "plans", ["parent_id"])

    with op.batch_alter_table("tasks") as batch_op:
        batch_op.create_foreign_key("fk_tasks_plan_id", "plans", ["plan_id"], ["id"])

    op.create_table(
        "notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["plan_id"], ["plans.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notes_user_id", "notes", ["user_id"])
    op.create_index("ix_notes_plan_id", "notes", ["plan_id"])

    with op.batch_alter_table("messages") as batch_op:
        batch_op.add_column(sa.Column("plan_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_messages_plan_id", "plans", ["plan_id"], ["id"])
    op.create_index("ix_messages_plan_id", "messages", ["plan_id"])


def downgrade() -> None:
    op.drop_index("ix_messages_plan_id", table_name="messages")
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_constraint("fk_messages_plan_id", type_="foreignkey")
        batch_op.drop_column("plan_id")
    op.drop_index("ix_tasks_plan_id", table_name="tasks")
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_constraint("fk_tasks_plan_id", type_="foreignkey")
        batch_op.drop_column("notification_ringtone")
        batch_op.drop_column("notification_minutes_before")
        batch_op.drop_column("plan_id")
        # Back to NOT NULL: any post-upgrade NULLs take the old defaults.
        batch_op.alter_column("alarm_enabled", existing_type=sa.Boolean(), nullable=False,
                              server_default=sa.true())
        batch_op.alter_column("alarm_minutes_before", existing_type=sa.Integer(), nullable=False,
                              server_default="0")
        batch_op.alter_column("notification_enabled", existing_type=sa.Boolean(), nullable=False,
                              server_default=sa.true())
    op.drop_index("ix_notes_plan_id", table_name="notes")
    op.drop_index("ix_notes_user_id", table_name="notes")
    op.drop_table("notes")
    op.drop_index("ix_plans_parent_id", table_name="plans")
    op.drop_index("ix_plans_user_id", table_name="plans")
    op.drop_table("plans")
