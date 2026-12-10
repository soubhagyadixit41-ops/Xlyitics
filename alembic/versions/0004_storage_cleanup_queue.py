"""Add durable storage cleanup retry records."""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0004_storage_cleanup_queue"
down_revision: Union[str, Sequence[str], None] = "0003_supabase_storage_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storage_cleanups",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("storage_backend", sa.String(length=20), nullable=False),
        sa.Column("storage_bucket", sa.String(length=128), nullable=True),
        sa.Column("storage_object_path", sa.String(length=1024), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_storage_cleanups_status", "storage_cleanups", ["status"])


def downgrade() -> None:
    op.drop_index("ix_storage_cleanups_status", table_name="storage_cleanups")
    op.drop_table("storage_cleanups")
