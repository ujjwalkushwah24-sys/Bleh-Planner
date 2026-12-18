"""per-task alarm ringtone (empty = use user's global alarm tone)"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_task_ringtone"
down_revision: Union[str, None] = "0002_notification_prefs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("alarm_ringtone", sa.String(255), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("tasks", "alarm_ringtone")
