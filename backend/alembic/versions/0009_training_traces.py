"""add consent metadata and verified training traces

Revision ID: 0009_training_traces
Revises: 0008_firebase_link_metadata
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_training_traces"
down_revision: Union[str, None] = "0008_firebase_link_metadata"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("training_consent", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("training_consent_version", sa.String(length=40), nullable=True))
    op.add_column("users", sa.Column("training_consent_at", sa.DateTime(), nullable=True))
    op.create_table(
        "training_traces",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("proposal_payload", sa.JSON(), nullable=False),
        sa.Column("outcome_payload", sa.JSON(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("lifecycle_status", sa.String(length=40), nullable=False),
        sa.Column("eligible_for_training", sa.Boolean(), nullable=False),
        sa.Column("consent_version", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_training_traces_user_id", "training_traces", ["user_id"])
    op.create_index("ix_training_traces_lifecycle_status", "training_traces", ["lifecycle_status"])
    op.create_index("ix_training_traces_eligible_for_training", "training_traces", ["eligible_for_training"])
    op.create_index("ix_training_traces_expires_at", "training_traces", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_training_traces_expires_at", table_name="training_traces")
    op.drop_index("ix_training_traces_eligible_for_training", table_name="training_traces")
    op.drop_index("ix_training_traces_lifecycle_status", table_name="training_traces")
    op.drop_index("ix_training_traces_user_id", table_name="training_traces")
    op.drop_table("training_traces")
    op.drop_column("users", "training_consent_at")
    op.drop_column("users", "training_consent_version")
    op.drop_column("users", "training_consent")
