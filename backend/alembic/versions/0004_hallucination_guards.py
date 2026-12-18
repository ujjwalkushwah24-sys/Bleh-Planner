"""pending chat actions and undo records for hallucination guards"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_hallucination_guards"
down_revision: Union[str, None] = "0003_task_ringtone"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pending_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("source_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("actions", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pending_actions_user_id", "pending_actions", ["user_id"])
    op.create_index("ix_pending_actions_expires_at", "pending_actions", ["expires_at"])
    op.create_table(
        "undo_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False, server_default="Last change"),
        sa.Column("inverse", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_undo_records_user_id", "undo_records", ["user_id"])
    op.create_index("ix_undo_records_expires_at", "undo_records", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_undo_records_expires_at", table_name="undo_records")
    op.drop_index("ix_undo_records_user_id", table_name="undo_records")
    op.drop_table("undo_records")
    op.drop_index("ix_pending_actions_expires_at", table_name="pending_actions")
    op.drop_index("ix_pending_actions_user_id", table_name="pending_actions")
    op.drop_table("pending_actions")
