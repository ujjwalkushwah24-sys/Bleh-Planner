"""Per-category/weekday notification preferences."""
from alembic import op
import sqlalchemy as sa

revision = "0002_notification_prefs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_prefs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_notification_prefs_user_id", "notification_prefs", ["user_id"])
    op.create_index("ix_notification_prefs_category", "notification_prefs", ["category"])


def downgrade() -> None:
    op.drop_table("notification_prefs")
