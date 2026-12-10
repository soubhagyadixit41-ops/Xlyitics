"""Add storage backend metadata for persistent dataset files."""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0003_supabase_storage_metadata"
down_revision: Union[str, Sequence[str], None] = "0002_auth_refresh_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("datasets", sa.Column("storage_backend", sa.String(length=20), nullable=False, server_default="local"))
    op.add_column("datasets", sa.Column("storage_bucket", sa.String(length=128), nullable=True))
    op.add_column("datasets", sa.Column("storage_object_path", sa.String(length=1024), nullable=True))
    op.add_column("datasets", sa.Column("mime_type", sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column("datasets", "mime_type")
    op.drop_column("datasets", "storage_object_path")
    op.drop_column("datasets", "storage_bucket")
    op.drop_column("datasets", "storage_backend")
